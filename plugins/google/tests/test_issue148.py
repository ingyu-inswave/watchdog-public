"""Outlook 형 달력 — 칸이 곧 날짜인 화면(이슈 #148).

단언은 **계약 속성**으로 짚는다(문자열 문구가 아니라 `data-cell`·`data-caldrag`
같은 마크업과 서버가 받는 필드). `test_issue141.py` 머리말이 정본인 이유와 같다.

이 판이 지켜야 하는 계약 셋:
  1. 달력이 보내는 것은 **절대 날짜**다 — `delta` 를 보내는 순간 "값 없는 마감을
     새로 놓는" 동작이 표현 불가가 된다(#141 이 그 자리를 이미 지불했다).
  2. 로드맵의 delta 계약은 **살아 있다** — 한 화면을 고치다 다른 화면을
     죽이지 않는다.
  3. `touch-action:none` 은 **끄는 블록에만** — 조상에 걸면 두 손가락을
     브라우저에서 뺏는다(#145 가 되돌린 자리).
"""
import datetime
import re

import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import calendar_page as C  # noqa: E402
import issues
import projects
import tracker
import ui
from helpers import LiveConsole, css_rule

TODAY = "2026-08-21"          # 금요일. 그 달 1일은 토요일 → 그리드는 07-27 부터


def _decls(css):
    """CSS 에서 주석을 걷어낸 선언부만. 주석이 규칙을 인용하는 이 저장소에선
    통짜 카운트가 거짓 양성을 낸다."""
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def _ancestor_classes(html, cls):
    """`class` 에 `cls` 가 든 **첫 요소**의 조상들이 가진 class 집합.
    못 찾으면 None. 표준 라이브러리 파서로 여는/닫는 태그를 세어 실제 중첩을
    본다 — 문자열 인덱스 비교는 중첩과 형제를 구분하지 못한다."""
    import html.parser as _hp

    class _P(_hp.HTMLParser):
        VOID = {"br", "img", "input", "meta", "link", "hr", "source"}

        def __init__(self):
            super().__init__()
            self.stack, self.found = [], None

        def handle_starttag(self, tag, attrs):
            classes = set(dict(attrs).get("class", "").split())
            if self.found is None and cls in classes:
                self.found = {c for _t, cs in self.stack for c in cs}
            if tag not in self.VOID:
                self.stack.append((tag, classes))

        def handle_startendtag(self, tag, attrs):
            pass

        def handle_endtag(self, tag):
            for i in range(len(self.stack) - 1, -1, -1):
                if self.stack[i][0] == tag:
                    del self.stack[i:]
                    break

    p = _P()
    p.feed(html)
    return p.found


# ── 창 산술 ────────────────────────────────────────────────────────────────

class TestWindow:
    def test_month_window_is_whole_weeks_around_the_month(self):
        start, end, anchor = C.month_window(0, TODAY)
        assert anchor == datetime.date(2026, 8, 1)
        assert start.weekday() == 0                  # 월요일 시작
        assert (end - start).days % 7 == 0
        # 그 달을 통째로 감싼다(1일·말일이 창 안, 반열림)
        assert start <= anchor and datetime.date(2026, 8, 31) < end
        assert start == datetime.date(2026, 7, 27)
        assert end == datetime.date(2026, 9, 7)

    def test_month_off_crosses_the_year(self):
        # 12월에서 한 칸 더 가면 **다음 해 1월**이다 — 월 인덱스 산술이
        # 12 로 되감기지 않으면 여기서 터진다.
        _s, _e, anchor = C.month_window(1, "2026-12-15")
        assert anchor == datetime.date(2027, 1, 1)
        _s, _e, anchor = C.month_window(-1, "2026-01-15")
        assert anchor == datetime.date(2025, 12, 1)

    def test_week_window_is_seven_days_from_monday(self):
        start, end, anchor = C.week_window(0, TODAY)
        assert start == datetime.date(2026, 8, 17) and start.weekday() == 0
        assert (end - start).days == 7 and anchor == start
        assert C.week_window(2, TODAY)[0] == datetime.date(2026, 8, 31)

    def test_off_is_clamped_and_non_int_is_zero(self):
        assert C.off_int("x") == 0 and C.off_int(None) == 0
        assert C.off_int(10 ** 9) == C.MAX_OFF
        assert C.off_int(-10 ** 9) == -C.MAX_OFF
        # clamp 가 살아 있으면 극단값도 date 연산으로 안 터진다
        assert C.month_window(10 ** 9, TODAY)[2].year > 2000

    def test_view_of_folds_unknown_to_month(self):
        assert C.view_of("week") == "week"
        assert C.view_of("month") == "month"
        assert C.view_of("gantt") == "month" and C.view_of("") == "month"

    def test_cells_fill_whole_weeks(self):
        start, end, _a = C.month_window(0, TODAY)
        cs = C.cells(start, end)
        assert len(cs) == 42 and len(cs) % 7 == 0
        assert cs[0] == start and cs[-1] == end - datetime.timedelta(days=1)


# ── 항목 고르기 ────────────────────────────────────────────────────────────

class TestItems:
    def _rows(self):
        return [
            {"id": 1, "title": "마감만", "state": "open",
             "due": "2026-08-25", "promised": ""},
            {"id": 2, "title": "둘 다", "state": "doing",
             "due": "2026-08-26", "promised": "2026-08-20"},
            {"id": 3, "title": "끝난 것", "state": "done",
             "due": "2026-08-25", "promised": ""},
            {"id": 4, "title": "창 밖", "state": "open",
             "due": "2027-01-01", "promised": ""},
            {"id": 5, "title": "쓰레기 날짜", "state": "open",
             "due": "언젠가", "promised": None},
        ]

    def test_done_is_not_drawn(self):
        start, end, _a = C.month_window(0, TODAY)
        got = C.issue_items(self._rows(), start, end)
        assert all("끝난 것" not in i["title"] for i in got)

    def test_one_issue_can_hold_two_dates(self):
        start, end, _a = C.month_window(0, TODAY)
        got = [i for i in C.issue_items(self._rows(), start, end)
               if i["title"].startswith("#2")]
        assert {i["kind"] for i in got} == {"due", "promised"}
        assert {i["date"] for i in got} == {"2026-08-26", "2026-08-20"}

    def test_out_of_window_and_garbage_are_skipped_not_fatal(self):
        start, end, _a = C.month_window(0, TODAY)
        got = C.issue_items(self._rows(), start, end)
        assert all("창 밖" not in i["title"] for i in got)
        assert all("쓰레기" not in i["title"] for i in got)
        # 나머지는 살아 있다 — 값 하나가 화면을 접지 않는다
        assert any(i["title"].startswith("#1") for i in got)

    def test_issue_items_target_the_absolute_endpoint(self):
        start, end, _a = C.month_window(0, TODAY)
        it = [i for i in C.issue_items(self._rows(), start, end)
              if i["title"].startswith("#1")][0]
        assert it["url"] == "/issues/1/date" and it["field"] == "due"
        assert it["mid"] == ""

    def test_milestone_without_project_key_is_shown_but_not_draggable(self):
        start, end, _a = C.month_window(0, TODAY)
        got = C.milestone_items(
            [{"id": 9, "label": "키 없음", "due": "2026-08-22"},
             {"id": 8, "label": "키 있음", "due": "2026-08-22",
              "project_key": "p1", "project_name": "P"}], start, end)
        by = {m["title"]: m for m in got}
        assert by["키 없음"]["url"] == "" and by["키 없음"]["href"] == ""
        assert by["키 있음"]["url"] == "/projects/p1/milestone/date"
        assert by["키 있음"]["field"] == "due" and by["키 있음"]["mid"] == "8"

    def test_by_day_orders_milestone_then_promise_then_due(self):
        day = "2026-08-22"
        got = C.by_day([
            {"kind": "due", "date": day, "title": "b"},
            {"kind": "ms", "date": day, "title": "c"},
            {"kind": "promised", "date": day, "title": "a"},
        ])
        assert [i["kind"] for i in got[day]] == ["ms", "promised", "due"]

    def test_same_kind_sorts_by_number_not_string(self):
        """칸에 보이는 것이 번호뿐인 화면이라 그 순서가 곧 읽는 순서다 —
        문자열 정렬이면 `#10 · #11 · #4` 가 된다(390px 캡처에서 실측)."""
        day = "2026-08-22"
        got = C.by_day([{"kind": "due", "date": day, "title": f"#{n} t",
                         "num": n} for n in (10, 4, 11, 2)])
        assert [i["num"] for i in got[day]] == [2, 4, 10, 11]

    def test_click_swallow_is_time_bounded(self):
        """click 이 안 오는 경로가 하나라도 있으면 이 리스너가 남아 한참 뒤의
        멀쩡한 탭을 먹는다 — 증상이 "가끔 안 눌린다"라 원인에 못 닿는다."""
        assert "setTimeout(done,700)" in C._JS
        assert "clearTimeout(tid)" in C._JS


# ── 렌더 계약 ──────────────────────────────────────────────────────────────

class TestRender:
    def _seed(self, conn):
        a = tracker.create(conn, "마감 이슈", due="2026-08-25", size="M")
        b = tracker.create(conn, "약속 이슈", promised="2026-08-27", size="M")
        pid = tracker.project_create(conn, "p1", "프로젝트 하나")
        mid = tracker.milestone_add(conn, pid, "이관 판", "2026-08-22")
        return a, b, mid

    def _render(self, view="month"):
        conn = tracker.connect()
        ids = self._seed(conn)
        conn.close()
        return ids, C.render_page("TOK", view_raw=view, off_raw="0",
                                  today=TODAY)

    def test_every_day_is_a_drop_target(self):
        _ids, html = self._render()
        start, end, _a = C.month_window(0, TODAY)
        for d in C.cells(start, end):
            assert f'data-cell="{d.isoformat()}"' in html

    def test_block_carries_absolute_save_contract(self):
        (a, _b, _m), html = self._render()
        assert (f'data-caldrag="1" data-url="/issues/{a}/date"'
                f' data-field="due" data-date="2026-08-25"') in html

    def test_롤오버_항목엔_손잡이가_없다(self):
        """독립 리뷰 I1 — 서버(`issues.handle_date`)엔 `today_on` 저장 경로가
        없어, 롤오버를 끌면 유일한 경로인 `field=due` 로 나가 원래 마감을
        되돌릴 수 없게 덮어쓴다. 손잡이 자체가 없어야 그 사고가 안 난다."""
        conn = tracker.connect()
        tracker.create(conn, "밀린 이슈", due="2026-08-01", size="M")
        conn.close()
        html = C.render_page("TOK", view_raw="month", off_raw="0", today=TODAY)
        assert "밀린 이슈" in html
        # 롤오버 블록의 여는 태그 안에 data-caldrag 가 없어야 한다.
        i = html.index("밀린 이슈")
        tag_start = html.rfind("<a", 0, i)
        tag_end = html.index(">", tag_start)
        assert "data-caldrag" not in html[tag_start:tag_end]

    def test_today_on_앵커_항목엔_손잡이가_없다(self):
        """`today_on` 이 있으면 그게 앵커다(§날짜 셋) — 끌면 `due` 가 덮인다."""
        conn = tracker.connect()
        tracker.create(conn, "today_on 이슈", due="2026-08-28",
                       today_on="2026-08-22", size="M")
        conn.close()
        html = C.render_page("TOK", view_raw="month", off_raw="0", today=TODAY)
        i = html.index("today_on 이슈")
        tag_start = html.rfind("<a", 0, i)
        tag_end = html.index(">", tag_start)
        assert "data-caldrag" not in html[tag_start:tag_end]

    def test_완료_항목엔_손잡이가_없다(self):
        """재리뷰 — I1 을 `roll`·`today_on` 두 갈래로만 닫아서 남은 구멍.
        완료 마크는 `done_at` 칸에서 그려지므로 앵커가 `due` 가 아니다 —
        끌면 `field=due` 로 나가 원래 마감을 영구히 덮고, 화면은 새로고침
        뒤 `done_at` 칸으로 되돌아가 제스처가 아무 일도 안 한 것처럼 보인다
        (이력만 조용히 사라지는 쪽이 눈에 띄는 실패보다 나쁘다)."""
        conn = tracker.connect()
        iid = tracker.create(conn, "완료된 이슈", due="2026-08-28", size="M")
        tracker.update(conn, iid, state="done")
        # done_at 은 tracker.update 가 실제 벽시계로 찍는다(시한폭탄 수리,
        # 2026-09-07) — TODAY 기준 렌더 창 안 고정 시각으로 덮어써야 실제
        # 날짜와 무관하게 초록이다.
        conn.execute("UPDATE issue SET done_at=? WHERE id=?",
                     (f"{TODAY}T09:00:00", iid))
        conn.commit()
        conn.close()
        html = C.render_page("TOK", view_raw="month", off_raw="0", today=TODAY)
        assert "완료된 이슈" in html
        i = html.index("완료된 이슈")
        tag_start = html.rfind("<a", 0, i)
        tag_end = html.index(">", tag_start)
        assert "data-caldrag" not in html[tag_start:tag_end]

    def test_milestone_block_carries_mid(self):
        (_a, _b, mid), html = self._render()
        assert (f'data-url="/projects/p1/milestone/date" data-field="due"'
                f' data-date="2026-08-22" data-mid="{mid}"') in html

    def test_screen_never_sends_delta(self):
        """이 화면의 저장 계약은 절대 날짜 하나다. `&delta=` 가 붙는 순간
        '값 없는 마감을 새로 놓기'가 표현 불가가 된다(#141 이 지불한 값)."""
        assert "&delta=" not in C._JS and "delta" not in C._JS

    def test_roadmap_delta_contract_still_lives(self):
        """한 화면을 고치다 다른 화면을 죽이지 않는다 — 로드맵은 여전히 delta."""
        assert "&delta=" in ui.TRACKDRAG_JS

    def test_token_rides_on_the_calendar_root(self):
        _ids, html = self._render()
        assert 'class="cal" data-token="TOK"' in html

    def test_view_switch_resets_off(self):
        """월 off 와 주 off 는 단위가 다르다 — 그대로 실어 나르면 '월 3칸 앞'을
        누른 사람이 3주 앞으로 떨어진다."""
        conn = tracker.connect()
        conn.close()
        html = C.render_page("TOK", view_raw="month", off_raw="3", today=TODAY)
        # remember=1 은 탭만의 cal.view 저장 표식(이슈 #189 8항)
        assert 'href="/calendar?view=week&off=0&remember=1"' in html
        # 나눔 단추(이슈 #2308 판 3) — 고른 칸만 `on`(`--sel-bg`)·`aria-current`, 채운 강조 단추가 아니다
        assert ('<a data-seg="month" class="on" aria-current="true"'
                ' href="/calendar?view=month&off=0&remember=1"') in html
        assert ('<a data-seg="week"'
                ' href="/calendar?view=week&off=0&remember=1"') in html
        # 같은 뷰의 ◀▶ 는 off 를 이어 간다
        assert 'href="/calendar?view=month&off=4"' in html
        assert 'href="/calendar?view=month&off=2"' in html

    def test_주_뷰는_시간_그리드로_이관되고_흡수된_마커가_보인다(self):
        """스테이지 2 계약 교체(이 태스크가 명시적으로 결정) — 주 뷰는 더
        이상 `data-cell` 배치판이 아니라 `cal_grid.time_grid`(날짜별
        `data-day` 칸 + 종일 레인)로 그려진다. 월 뷰는 옛 배치판을 그대로
        유지하는지도 여기서 함께 잰다 — "배치판을 지우지 않는다" 규칙엔
        지금 이 단언 말고 그물이 없어서, 나중에 누가 조용히 걷어내도
        아무것도 안 빨개진다. 흡수된 마감(○)이 종일 레인에서 실제로
        보이는지까지 재는 게 핵심이다 — 칸 개수만 재면 마커 없이 빈 주가
        렌더돼도 초록이 나온다."""
        conn = tracker.connect()
        # 클래스 공유 _seed 의 마감(08-25)은 이 주 창(08-17~08-24) 밖이라
        # 못 쓴다 — 창 안에 드는 마감을 직접 심는다.
        tracker.create(conn, "주간 마감", due="2026-08-20", size="M")
        conn.close()

        month_html = C.render_page("TOK", view_raw="month", off_raw="0",
                                   today=TODAY)
        assert "data-cell=" in month_html and 'data-day="' not in month_html

        week_html = C.render_page("TOK", view_raw="week", off_raw="0",
                                  today=TODAY)
        # round 2 리뷰: 종일 레인의 날짜 칸도 이제 data-cell 을 단다(배치판
        # 드래그 하네스가 레인에 드롭할 자리가 필요해서, cal_grid.time_grid
        # 가 그렇게 바뀌었다) — 그래서 `data-cell=` 카운트로는 더 이상 주
        # 뷰와 월 뷰를 못 가른다. 배치판 자체의 표식(calgrid 컨테이너)으로
        # 다시 못 박는다 — "배치판을 지우지 않는다" 규칙을 지키는 유일한
        # 그물이 이거다.
        # `_CSS` 는 모든 렌더에 `.calgrid{...}` 규칙을 싣기 때문에 맨 문자열
        # "calgrid" 는 늘 나온다 — DOM 요소의 class 속성값(`class="calgrid `)
        # 으로 좁혀야 실제 배치판 컨테이너 유무를 잰다.
        assert 'class="calgrid' not in week_html
        assert week_html.count('data-day="') == 7
        assert "alllane" in week_html
        assert "주간 마감" in week_html

    def test_롤오버_경과일_배지가_렌더에_보인다(self):
        """기한이 지난 미완료는 오늘 칸으로 롤오버되며 `N일 지남` 배지를
        제목에 단다(`calendar_page._from_mark`) — 배지가 없으면 롤오버는
        그냥 '마감을 오늘로 슬쩍 당긴 것'처럼 보여 지연이 화면에서 지워진다.
        실제 렌더 문자열에 배지가 찍히는지는 지금까지 어떤 테스트도 안 쟀다."""
        conn = tracker.connect()
        tracker.create(conn, "밀린 이슈", due="2026-08-01", size="M")
        conn.close()
        html = C.render_page("TOK", view_raw="month", off_raw="0",
                             today=TODAY)
        assert "밀린 이슈" in html and "일 지남" in html

    def test_out_of_month_cells_are_dimmed_not_dropped(self):
        _ids, html = self._render()
        assert 'class="cell out" data-cell="2026-07-27"' in html
        assert 'data-cell="2026-08-03"' in html

    def test_arrows_die_at_the_clamp(self):
        """clamp 에 닿으면 ◀▶ 는 같은 페이지를 낸다 — 살아 보이는 버튼이
        아무 일도 안 하면 "안 눌린다"로 읽힌다."""
        html = C.render_page("TOK", off_raw=str(C.MAX_OFF), today=TODAY)
        assert f'<a class="ob ib dead" href="/calendar?view=month&off={C.MAX_OFF + 1}"' in html
        assert f'<a class="ob ib" href="/calendar?view=month&off={C.MAX_OFF - 1}"' in html

    def test_saturday_color_matches_head_and_cell(self):
        """머리(`.calhead b.sat`)와 칸이 갈리면 토요일이 머리에서만 파랗다."""
        _ids, html = self._render()
        assert 'class="cell sat" data-cell="2026-08-01"' in html
        assert "color:var(--accent)" in css_rule(C._CSS, ".cell.sat .dnum")

    def test_today_cell_is_marked(self):
        _ids, html = self._render()
        assert f'today" data-cell="{TODAY}"' in html


class TestTray:
    """'미지정' 트레이 — 이 사슬의 뿌리가 되는 요구가 "드래그로 달력에
    **올려놓는** 형태"(#130)다. 이미 날짜가 있는 블록을 옮기는 것만으로는 그
    동작이 안 된다: 값이 없는 이슈는 칸에 설 자리가 없어 끌 대상이 없다."""

    def _render(self, n=3):
        conn = tracker.connect()
        ids = [tracker.create(conn, f"날짜 없는 일 {i}", size="M") for i in range(n)]
        tracker.create(conn, "날짜 있는 일", due="2026-08-25", size="M")
        d = tracker.create(conn, "끝난 일", size="M")
        tracker.update(conn, d, state="done")
        conn.close()
        # **트레이는 월 뷰에 없다**(2026-09-02 사용자 요청 — 월 뷰는 달력만).
        # 계약 자체는 그대로라 뷰만 옮겨 잰다.
        return ids, C.render_page("TOK", view_raw="week", off_raw="0",
                                  today=TODAY)

    def test_undated_issues_are_draggable_from_the_tray(self):
        ids, html = self._render()
        assert '<details class="card caltray fold-inline"' in html
        for i in ids:
            assert (f'data-caldrag="1" data-url="/issues/{i}/date"'
                    f' data-field="due" data-date=""') in html

    def test_tray_start_value_is_empty_so_any_cell_is_a_change(self):
        """빈 출발값이 절대 계약의 값이 나오는 자리다 — delta 로는 없는 값에
        이동량을 더할 수 없어 이 동작 자체가 표현 불가다."""
        rows = [{"id": 7, "title": "t", "state": "open"}]
        it = C.tray_items(rows)[0]
        assert it["date"] == "" and it["field"] == "due"
        assert it["url"] == "/issues/7/date"

    def test_tray_skips_done_and_dated(self):
        _ids, html = self._render()
        i = html.index('<details class="card caltray fold-inline"')
        tray = html[i:html.index("</details>", i)]
        assert "날짜 없는 일 0" in tray
        assert "날짜 있는 일" not in tray and "끝난 일" not in tray

    def test_empty_tray_draws_nothing(self):
        """"미지정 0건"을 늘 띄우면 그 줄이 곧 배경이 되어, 정말 쌓였을 때도
        눈에 안 들어온다."""
        conn = tracker.connect()
        tracker.create(conn, "날짜 있는 일", due="2026-08-25", size="M")
        conn.close()
        # `caltray` 는 CSS 에도 있다(`.caltray .trayrow`) — **카드 태그**를 짚어라
        # (#240 D 부터 카드는 `<details>` 접이다)
        assert ('<details class="card caltray fold-inline"'
                not in C.render_page("TOK", off_raw="0", today=TODAY))

    def test_tray_says_how_many_it_cut(self):
        """조용한 절단 금지 — 잘린 건수를 화면이 말한다."""
        _ids, html = self._render(n=C.TRAY_MAX + 4)
        # 문구는 「전체 중 앞선 N건」(이슈 #760 G3-24 — 옛 「앞선 N건만 — 전체 M건」)
        assert f"{C.TRAY_MAX + 4}건 중 앞선 {C.TRAY_MAX}건" in html

    def test_tray_lives_inside_the_drag_anchor(self):
        """`.cal` 이 포인터를 거는 안정 노드다 — 트레이가 그 밖에 있으면
        거기서 시작한 드래그는 잡을 곳이 없다(`el.closest('.cal')`).

        **등장 순서로 재면 안 된다**(독립 리뷰 I3): 트레이를 `.cal` 의 닫는
        태그 뒤로 빼도 순서는 그대로라 초록인데, `closest('.cal')` 이 null 이
        되어 트레이 드래그가 통째로 죽는다. 조상을 세어야 한다."""
        _ids, html = self._render()          # 주 뷰(트레이가 사는 곳)
        assert "closest('.cal')" in C._JS
        assert _ancestor_classes(html, "caltray") is not None
        assert "cal" in _ancestor_classes(html, "caltray")
        # 칸 안 블록도 같은 앵커 아래에 있어야 한다(같은 하네스가 집는다).
        # `.calgrid` 는 월 뷰에만 있으므로 그 뷰에서 잰다 — 주·일 뷰의 같은
        # 자리는 `.alllane` 이고 그것도 함께 본다.
        month = C.render_page("TOK", view_raw="month", off_raw="0", today=TODAY)
        assert "cal" in _ancestor_classes(month, "calgrid")
        assert "cal" in _ancestor_classes(html, "alllane")

    def test_tray_label_matches_what_it_counts(self):
        """**독립 리뷰 I1.** 이 트레이가 세는 것도 드롭이 쓰는 것도 `due` 하나다.
        "날짜 미지정"이라 부르면 `promised` 만 있는 이슈가 그리드에 ● 로 서면서
        동시에 트레이에 잡혀, 화면이 한 이슈를 두고 두 말을 한다."""
        conn = tracker.connect()
        pid = tracker.create(conn, "약속만 있는 일", promised="2026-08-26", size="M")
        conn.close()
        # 두 단언이 이제 서로 다른 뷰에 산다 — 트레이는 월 뷰에 없고(2026-09-02
        # 사용자 요청), 약속일 08-26 은 TODAY(08-21)의 주 창(08-17~23) 밖이라
        # 주 뷰 칸에는 안 선다. 어휘 규칙 자체는 둘 다에서 같다.
        week = C.render_page("TOK", view_raw="week", off_raw="0", today=TODAY)
        assert "마감 미지정" in week and "날짜 미지정" not in week
        # 같은 이슈가 칸에도 서는 것은 정상이다 — 어휘가 그걸 말해야 한다
        month = C.render_page("TOK", view_raw="month", off_raw="0", today=TODAY)
        assert f'data-url="/issues/{pid}/date" data-field="promised"' in month

    def test_back_to_calendar_survives_the_allowlist(self):
        """**독립 리뷰 I2.** 블록 링크는 전부 `?back=/calendar` 를 싣는데
        허용목록에 없으면 서버가 조용히 버리고 저장 뒤 `/issues` 로 튄다 —
        보고 있던 달을 잃는다. 라이브 게이트는 URL 문자열만 보므로 초록이다."""
        assert issues.safe_back("/calendar") == "/calendar"

    def test_milestone_tip_says_it_has_a_bar(self):
        """**독립 리뷰 I4.** 달력은 마일스톤을 마감 한 칸으로만 그린다 — ◆ 를
        끌면 기간이 늘어난다는 사실을 화면 어디서도 알 수 없었다."""
        start, end, _a = C.month_window(0, TODAY)
        got = C.milestone_items(
            [{"id": 8, "label": "막대 있음", "due": "2026-08-22",
              "start": "2026-08-10", "project_key": "p1",
              "project_name": "P"},
             {"id": 9, "label": "막대 없음", "due": "2026-08-22",
              "project_key": "p1", "project_name": "P"}], start, end)
        html = {it["title"]: C._ev(it) for it in got}
        assert "2026-08-10 ~" in html["막대 있음"]
        assert "~" not in html["막대 없음"]

    def test_tray_keeps_titles_on_narrow_screens(self):
        """칸 안 블록은 좁은 화면에서 제목을 접지만(47px) 트레이는 고른다 —
        무엇을 올릴지 정하는 자리라 번호만으로는 못 고른다."""
        assert "display:inline" in css_rule(C._CSS, ".caltray .ev .t")


# ── 함정 세 개(실측에서 온 것) ─────────────────────────────────────────────

class TestTraps:
    def test_touch_action_none_is_only_on_the_dragged_block(self):
        """조상 상자에 걸면 두 손가락을 브라우저에서 뺏는다(#145)."""
        css = C._CSS
        assert "touch-action:none" in css_rule(css, ".ev")
        # **none 은 한 번뿐이어야 한다** — `.ev` 에 남긴 채 조상에 하나 더
        # 거는 변이가 위 단언만으로는 통과한다(칸 선택자는
        # `.calhead,.calgrid{…}` 처럼 묶여 있어 규칙 단위로 짚는 것으로는
        # 다 못 훑는다). `.ev.ev-fix` 의 `touch-action:auto` 는 이 셈에서
        # 뺀다 — 그건 조상에 새로 건 none 이 아니라, 끌 수 없는 자손
        # (_ev_fixed, 종일 칩)이 `.ev` 에서 물려받은 none 을 도로 벗는
        # **반대 방향** 선언이다(#148 Task 13 라이브 게이트 실측 — 없으면
        # 이 칩 위 스와이프가 스크롤은 죽이고 드래그는 시작하지도 않는
        # 죽은 자리가 된다).
        # 주석은 빼고 센다 — 이 규칙의 주석이 스스로 `touch-action:none` 을
        # 인용하고 있어 통짜 카운트로는 못 가른다.
        assert _decls(css).count("touch-action:none") == 1
        # **`none` 하나만 세면 총원이 새다**(Minor, 독립 리뷰) — 조상에
        # `touch-action:pan-y` 처럼 `none` 이 아닌 값을 새로 거는 변이는
        # 위 단언을 그대로 통과한다(그 문자열 자체가 `none` 이 아니므로).
        # `none`(끄는 블록 하나) + `auto`(`.ev.ev-fix` 의 반대 방향 되돌림
        # 하나) = 2 로 총원을 고정해야 셋째 선언이 새로 끼는 걸 잡는다.
        assert len(re.findall(r"touch-action:[a-z-]+", _decls(css))) == 2
        assert "touch-action" not in css_rule(css, ".cell")
        assert "touch-action:auto" in css_rule(css, ".ev.ev-fix")

    def test_ghost_cannot_swallow_the_drop_target(self):
        """고스트가 포인터를 먹으면 `elementFromPoint` 가 늘 고스트를 집어
        드롭 칸이 영영 안 잡힌다."""
        assert "pointer-events:none" in css_rule(C._CSS, ".calghost")
        assert "elementFromPoint" in C._JS

    def test_no_negative_horizontal_margin_in_cells(self):
        """#141 실측 — 절대배치 마커에 음수 마진을 걸면 그만큼 밀린다. 이
        화면엔 그런 마커가 없지만 겹침은 드롭 판정을 통째로 흔든다."""
        assert not re.search(r"margin(-left|-right)?:[^;}]*-\d", C._CSS)

    def test_css_comments_are_closed(self):
        """CSS 주석의 `*/` 하나가 다음 규칙을 통째로 지운다 — 문자열 그물은
        버려진 규칙에서도 초록이다."""
        assert C._CSS.count("/*") == C._CSS.count("*/")

    def test_drag_harness_does_not_collide_with_the_other_two(self):
        """`ui.TRACKDRAG_JS`·`plan._JS` 는 모든 페이지에 실린다 — 속성 이름이
        겹치면 한 번의 누름을 두 하네스가 함께 집는다."""
        import plan
        assert "[data-caldrag]" in C._JS
        assert "data-caldrag" not in ui.TRACKDRAG_JS
        assert "data-caldrag" not in plan._JS
        assert "[data-drag]" not in C._JS

    def test_block_disables_the_browsers_own_link_drag(self):
        """데스크톱 실측(2026-08-21) — 링크를 끌면 네이티브 드래그가 시작되고
        우리 포인터가 `pointercancel` 로 끊긴다. 그때 마지막으로 집힌 칸이
        저장값이 돼서 **손가락이 지나가던 중간 칸에 날짜가 박혔다**. 폰엔 그
        제스처가 없어 터치 레인만으로는 초록이다."""
        it = {"kind": "due", "date": "2026-08-25", "title": "#1 t",
              "href": "/issues/1", "url": "/issues/1/date", "field": "due",
              "mid": ""}
        assert 'draggable="false"' in C._ev(it)
        assert "'dragstart'" in C._JS
        assert "user-select:none" in css_rule(C._CSS, ".ev")

    def test_edge_autoscroll_reaims_after_scrolling(self):
        """블록엔 `touch-action:none` 이 걸려 있어 끄는 동안 페이지가 스스로
        안 굴러간다 — 가장자리 자동 스크롤이 없으면 화면 밖 주로는 못 옮긴다
        (390x700 실측: 첫 주 → 마지막 주 경로가 통째로 없었다). 스크롤 뒤
        좌표가 같아도 칸을 다시 집어야 화면만 흐르지 않는다."""
        i = C._JS.index("function edge(seq)")
        body = C._JS[i:i + 900]
        assert "scrollBy" in body and "aim(g.x,g.y)" in body
        # 아래쪽 띠는 하단 탭 높이를 얹는다 — 안 얹으면 띠가 통째로 탭 뒤에
        # 깔려 "스크롤은 도는데 저장이 안 되는" 자리가 된다(390x700 실측).
        assert "querySelector('nav')" in body and "mb=m+nh" in body
        assert "requestAnimationFrame(function(){edge(seq)})" in C._JS
        # 드래그 **세대** — 드롭 직후 16ms 안에 다음 드래그가 시작되면 이미 큐에
        # 들어간 프레임이 새 드래그를 자기 것으로 보고 계속 돌아 루프가 둘이 된다
        # (스크롤 속도가 배로 뛴다). 상태(g)만으로는 못 가른다.
        assert "g.seq=++SEQ" in C._JS and "g.seq!==seq" in body

    def test_fab_is_hidden_while_dragging(self):
        """오른쪽 아래 모서리 칸을 FAB 가 통째로 덮는다(390px 실측) —
        거기 놓으면 `elementFromPoint` 가 FAB 를 집어 드롭이 조용히 취소됐다."""
        assert "body.caldragging .fab" in C._CSS
        assert "classList.add('caldragging')" in C._JS
        assert "classList.remove('caldragging')" in C._JS

    def test_cancel_is_not_a_save(self):
        """**독립 리뷰 C1.** `pointercancel` 을 `drop` 에 묶으면 사용자가 손을
        뗀 적이 없는데 마지막으로 집힌 칸이 저장된다 — 트레이 칩은 원래 날짜가
        없던 이슈라 취소 한 번이 없던 마감을 만들어 낸다(실측 POST 확인)."""
        assert "window.addEventListener('pointercancel',cancel)" in C._JS
        assert "window.addEventListener('pointercancel',drop)" not in C._JS
        assert "window.addEventListener('pointerup',drop)" in C._JS
        i = C._JS.index("function cancel(e)")
        body = C._JS[i:C._JS.index("\n  }", i)]
        # 취소 경로엔 쓰기가 **직접도 간접도** 없다. `fetch` 만 보면
        # `function cancel(e){drop(e)}` 변이가 통과한다(2026-08-21 실측).
        assert "fetch(" not in body and "drop(" not in body
        assert "cleanup(s)" in body        # 대신 화면을 되돌린다
        # 포인터를 뺏겼는데 up/cancel 이 안 오는 경로의 종료 신호(리뷰 Minor).
        # **우리가 잡은 노드에서 잃은 것만** 종료다 — 터치의 암묵 캡처를
        # 안 거르면 그게 드래그 *시작* 신호가 되어 폰 저장이 통째로 죽는다.
        i2 = C._JS.index("'lostpointercapture'")
        assert "e.target===g.cal" in C._JS[i2:i2 + 120]

    def test_click_swallow_is_scoped_to_the_dragged_block(self):
        """넓게 걸면 취소 드래그 직후 700ms 안의 *무관한* 탭이 먹힌다."""
        assert "if(!s.el.contains(ev.target))return;" in C._JS

    def test_blur_backstop_does_not_eat_a_live_drag(self):
        """포인터를 아직 잡고 있으면 드래그는 살아 있다(#141, 390px 실측)."""
        i = C._JS.index("function abort()")
        body = C._JS[i:i + 700]
        assert "hasPointerCapture" in body

    def test_tap_below_threshold_stays_a_link(self):
        """칸이 좁아 제목을 다 못 내는 화면이라 탭은 '열기'여야 한다."""
        assert "THRESH=6" in C._JS
        assert "if(!s.live)return" in C._JS


# ── 서버 계약 ──────────────────────────────────────────────────────────────

class TestServer:
    def _ms(self, due="2026-08-22", start=None):
        conn = tracker.connect()
        pid = tracker.project_create(conn, "p1", "P")
        mid = tracker.milestone_add(conn, pid, "M", due, start)
        conn.close()
        return mid

    def _post(self, mid, **fields):
        form = {k: [v] for k, v in fields.items()}
        form["mid"] = [str(mid)]
        return projects.handle_milestone_date("p1", form)

    def _due(self, mid):
        conn = tracker.connect()
        row = conn.execute("SELECT due FROM project_milestone WHERE id=?",
                           (mid,)).fetchone()["due"]
        conn.close()
        return row

    def test_absolute_date_saves(self):
        mid = self._ms()
        assert self._post(mid, field="due", date="2026-08-27")[:2] == (200, "ok")
        assert self._due(mid) == "2026-08-27"

    def test_delta_still_saves(self):
        mid = self._ms()
        assert self._post(mid, field="due", delta="3")[:2] == (200, "ok")
        assert self._due(mid) == "2026-08-25"

    def test_both_branches_at_once_is_refused(self):
        mid = self._ms()
        code, body, _ = self._post(mid, field="due", date="2026-08-27",
                                   delta="3")
        assert code == 400 and self._due(mid) == "2026-08-22"

    def test_neither_branch_is_refused(self):
        mid = self._ms()
        assert self._post(mid, field="due")[0] == 400

    def test_span_is_delta_only(self):
        """달력은 마일스톤을 마감 한 칸으로만 그린다 — 화면이 표현 못 하는
        동작을 서버에만 열어 두면 그 갈래는 아무도 안 밟는 채 낡는다."""
        mid = self._ms(due="2026-08-22", start="2026-08-10")
        code, _b, _l = self._post(mid, field="span", date="2026-08-27")
        assert code == 400 and self._due(mid) == "2026-08-22"
        # 로드맵의 span delta 는 그대로 산다
        assert self._post(mid, field="span", delta="2")[:2] == (200, "ok")

    def test_absolute_cannot_break_start_before_due(self):
        mid = self._ms(due="2026-08-22", start="2026-08-10")
        code, _b, _l = self._post(mid, field="due", date="2026-08-05")
        assert code == 400 and self._due(mid) == "2026-08-22"

    def test_absolute_rejects_garbage_and_out_of_range_years(self):
        mid = self._ms()
        for bad in ("언젠가", "2026-02-30", "9999-12-31", ""):
            assert self._post(mid, field="due", date=bad)[0] == 400
        assert self._due(mid) == "2026-08-22"

    def test_same_value_is_idempotent(self):
        """**`start == due` 인 행으로 재야 단축이 눌린다**(독립 리뷰 I3).
        start 없는 행은 단축을 지워도 그냥 UPDATE 하고 True 를 내므로, 그
        단언은 변이에서 살아남는다. 같은 값 재제출이 `start >= due` 가드에
        걸리지 않는 것은 오직 단축 덕이다."""
        conn = tracker.connect()
        pid = tracker.project_create(conn, "p1", "P")
        conn.execute("INSERT INTO project_milestone(project_id,label,start,due)"
                     " VALUES(?,?,?,?)", (pid, "같은 날", "2026-08-22",
                                          "2026-08-22"))
        conn.commit()
        mid = conn.execute("SELECT id FROM project_milestone"
                           " WHERE label='같은 날'").fetchone()["id"]
        conn.close()
        assert self._post(mid, field="due", date="2026-08-22")[:2] == (200, "ok")
        assert self._due(mid) == "2026-08-22"

    def test_wrong_project_touches_nothing(self):
        mid = self._ms()
        conn = tracker.connect()
        tracker.project_create(conn, "p2", "다른 프로젝트")
        conn.close()
        code, _b, _l = projects.handle_milestone_date(
            "p2", {"mid": [str(mid)], "field": ["due"], "date": ["2026-08-27"]})
        assert code == 400 and self._due(mid) == "2026-08-22"

    def test_issue_absolute_endpoint_is_the_one_the_screen_uses(self):
        conn = tracker.connect()
        iid = tracker.create(conn, "t", due="2026-08-25", size="M")
        conn.close()
        code, body, _l = issues.handle_date(
            iid, {"field": ["due"], "date": ["2026-08-28"]})
        assert (code, body) == (200, "ok")
        conn = tracker.connect()
        assert tracker.get(conn, iid)["due"] == "2026-08-28"
        conn.close()


# ── 조회 계약 ──────────────────────────────────────────────────────────────

class TestQueries:
    def test_dated_issues_between_is_half_open_and_skips_done(self):
        conn = tracker.connect()
        inside = tracker.create(conn, "안", due="2026-08-01", size="M")
        edge_end = tracker.create(conn, "끝 경계", due="2026-09-07", size="M")
        promised = tracker.create(conn, "약속", promised="2026-08-30", size="M")
        done = tracker.create(conn, "완료", due="2026-08-05", size="M")
        tracker.update(conn, done, state="done")
        empty = tracker.create(conn, "날짜 없음", size="M")
        got = {r["id"] for r in tracker.dated_issues_between(
            conn, "2026-07-27", "2026-09-07")}
        conn.close()
        assert inside in got and promised in got
        assert edge_end not in got and done not in got and empty not in got

    def test_milestones_in_window_only_active_projects(self):
        conn = tracker.connect()
        a = tracker.project_create(conn, "act", "도는 것")
        b = tracker.project_create(conn, "old", "닫힌 것")
        assert tracker.project_update(conn, b, state="done")
        m1 = tracker.milestone_add(conn, a, "M1", "2026-08-22")
        tracker.milestone_add(conn, b, "M2", "2026-08-23")
        got = tracker.milestones_in_window(conn, "2026-08-01", "2026-09-01")
        conn.close()
        assert [m["id"] for m in got] == [m1]
        assert got[0]["project_key"] == "act"

    def test_dated_issues_window_is_closed_open_on_both_ends(self):
        """양끝을 다 눌러야 한다(독립 리뷰 I3) — 시작 경계가 `>` 로 밀리면
        **그날 마감인 이슈가 화면에서 조용히 사라진다**(월 그리드의 start 는
        첫 월요일이다). 렌더의 `_in_window` 는 2차 필터라 못 살린다."""
        conn = tracker.connect()
        s_due = tracker.create(conn, "시작일 마감", due="2026-07-27", size="M")
        e_due = tracker.create(conn, "끝일 마감", due="2026-09-07", size="M")
        s_pro = tracker.create(conn, "시작일 약속", promised="2026-07-27", size="M")
        e_pro = tracker.create(conn, "끝일 약속", promised="2026-09-07", size="M")
        got = {r["id"] for r in tracker.dated_issues_between(
            conn, "2026-07-27", "2026-09-07")}
        conn.close()
        assert s_due in got and s_pro in got      # 시작은 포함
        assert e_due not in got and e_pro not in got   # 끝은 미포함

    def test_milestones_window_is_closed_open_on_both_ends(self):
        conn = tracker.connect()
        pid = tracker.project_create(conn, "act", "도는 것")
        first = tracker.milestone_add(conn, pid, "시작일", "2026-08-01")
        last = tracker.milestone_add(conn, pid, "끝일", "2026-09-01")
        got = {m["id"] for m in tracker.milestones_in_window(
            conn, "2026-08-01", "2026-09-01")}
        conn.close()
        assert first in got and last not in got

    def test_milestone_with_empty_due_is_not_shown(self):
        """빈 마감은 날짜가 아니다. `milestone_add` 가 막는 값이라 직접 넣어
        재고, 이 단언은 NULLIF 를 지워도 통과한다(범위 비교가 이미 뺀다) —
        그래서 그 방어는 `milestones_in_window` 주석이 스스로 밝힌다."""
        conn = tracker.connect()
        pid = tracker.project_create(conn, "act", "도는 것")
        conn.execute("INSERT INTO project_milestone(project_id,label,start,due)"
                     " VALUES(?,?,?,?)", (pid, "빈 마감", None, ""))
        conn.commit()
        got = tracker.milestones_in_window(conn, "2026-08-01", "2026-09-01")
        conn.close()
        assert got == []


# ── 배선 ───────────────────────────────────────────────────────────────────

class TestWiring:
    def test_calendar_has_a_door(self):
        """화면을 만들고 탭에 안 넣으면 URL 로만 닿는다(머지큐가 그랬다)."""
        assert ("/calendar", "달력") in [(p, l) for p, l, _ic
                                          in ui.SUBNAV["/issues"]]
        assert ui.GROUP["/calendar"] == "/issues"

    def test_route_passes_view_and_off(self, monkeypatch):
        """`/calendar` 페이지 함수(google `gscreens.calendar_page`)가 쿼리의 view·off 를 넘긴다."""
        got = {}
        monkeypatch.setattr(C, "render_page", lambda token="", **kw: got.update(kw) or "x")
        fn = ghelpers.page_fn("GET", "/calendar")
        assert fn("/calendar", {"view": ["week"], "off": ["2"]})[:2] == (200, "x")
        assert (got["view_raw"], got["off_raw"]) == ("week", "2")

    def test_live_get_renders_grid(self):
        conn = tracker.connect()
        tracker.create(conn, "라이브 마감", due=tracker.today_str(), size="M")
        conn.close()
        with LiveConsole() as c:
            code, html = c.get("/calendar")
            assert code == 200 and "data-cell=" in html and "라이브 마감" in html
            # 스테이지 2 — 주 뷰는 시간 그리드(일곱 data-day 칸 + 종일 레인)로
            # 이관됐다(월 뷰는 옛 배치판 그대로). off=1(다음 주)이면 오늘
            # 마감이 그 창 밖으로 빠지므로 off=0 으로 물어 같은 주 안에서
            # 확인한다 — 칸 구조만 재면 마커 없이 빈 주가 렌더돼도 초록이라,
            # 실제로 만든 마감이 레인에 보이는지까지 함께 잰다.
            code, wk = c.get("/calendar?view=week&off=0")
            # round 2 리뷰 — data-cell= 은 이제 레인 칸에도 붙어 주/월을
            # 못 가른다. calgrid(배치판 컨테이너)의 부재로 다시 잰다.
            assert (code == 200 and 'class="calgrid' not in wk
                    and wk.count('data-day="') == 7 and "라이브 마감" in wk)
