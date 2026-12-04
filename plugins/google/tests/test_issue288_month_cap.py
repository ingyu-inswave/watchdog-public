"""이슈 #288 — 칸 안 이슈 표시 개수 제한(월 칸 · 주·일 종일 레인 공용).

브라우저 없이 잴 수 있는 것만 잰다(마크업·CSS 문자열·서버 계약). 실제 칸
높이와 문서 높이는 `plugins/google/live/calendar-width.mjs` 의 높이 축이 재고, 변경 전
기준선은 `evidence/2026-09-02-cal-cap/baseline.json` 이다.

이 판의 계약 세 줄:
  ① 월 칸은 CELL_SHOW 줄까지만 **보인다** — 넘치면 N-1 줄 + 「+N건」 칩.
  ② 접힌 블록은 **지워지지 않는다** — 미리 그린 채 `.more` 로 숨긴다(드래그
     손잡이가 그대로 살아 있어, 한 번 펴면 계약에 구멍이 없다).
  ③ 집계(`n건`)와 트레이는 접이와 무관하다 — 조용한 절단 금지.
"""
import datetime
import re
import sys

import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import calendar_page as C  # noqa: E402
import tracker  # noqa: E402
from helpers import css_rule  # noqa: E402

TODAY = "2026-09-02"
DAY = "2026-09-10"          # 창 안이면서 오늘이 아닌 날(롤오버 마커와 안 섞인다)


def _seed(n, day=DAY):
    """같은 날에 마감이 걸린 이슈 n 건."""
    conn = tracker.connect()
    ids = [tracker.create(conn, f"칸 채우기 {i}", due=day, size="M") for i in range(n)]
    conn.close()
    return ids


def _cell_html(html, day=DAY):
    at = html.index(f'data-cell="{day}"')
    i = html.rindex("<div ", 0, at)
    # 칸은 중첩 div(.evwrap)를 갖는다 — **다음 칸**이 시작하기 전까지를 그 칸으로
    # 본다(그 칸 자신의 data-cell 을 다시 집지 않게 속성 뒤에서 찾는다).
    j = html.find('data-cell="', at + 12)
    return html[i:j] if j != -1 else html[i:]


# 칸 안 **바깥 요소**만 센다 — 래퍼(`.evwrap`)가 있으면 래퍼가 바깥이고 그 안의
# `.ev` 는 안 센다(앞 갈래가 안쪽 블록을 함께 먹어 두 번 잡히지 않는다).
_BLOCK_RE = re.compile(
    r'<div class="evwrap([^"]*)">\s*<(?:a|span) class="ev[^"]*"'
    r'|<(a|span) class="ev ([^"]*)"')


def _blocks(cell):
    """칸 안 바깥 요소들 — (태그, more 여부)."""
    out = []
    for m in _BLOCK_RE.finditer(cell):
        if m.group(1) is not None:
            out.append(("evwrap", " more" in m.group(1)))
        else:
            out.append((m.group(2), " more" in m.group(3)))
    return out


class TestCap:
    def test_상한_이하면_그대로_다_낸다(self):
        _seed(C.CELL_SHOW)
        cell = _cell_html(C.render_page("TOK", view_raw="month", today=TODAY))
        assert len(_blocks(cell)) == C.CELL_SHOW
        assert not any(more for _, more in _blocks(cell))
        assert "evmore" not in cell          # 칩이 없다

    def test_넘치면_상한보다_한_줄_적게_보이고_칩이_한_줄을_먹는다(self):
        """칩도 한 줄이다 — 3줄 상한에 3건을 내고 칩을 얹으면 4줄이 된다."""
        _seed(C.CELL_SHOW + 5)
        cell = _cell_html(C.render_page("TOK", view_raw="month", today=TODAY))
        blocks = _blocks(cell)
        assert len(blocks) == C.CELL_SHOW + 5           # 전부 그린다
        shown = [b for b in blocks if not b[1]]
        hidden = [b for b in blocks if b[1]]
        assert len(shown) == C.CELL_SHOW - 1
        assert len(hidden) == 6
        assert 'title="이 칸의 나머지 6건 펼치기/접기"' in cell
        assert '<span class="mo">+6건</span>' in cell

    def test_상한_바로_위에서_칩이_선다(self):
        """경계 — CELL_SHOW+1 건이면 숨는 것은 2건이다(칩이 한 줄을 가져간다)."""
        _seed(C.CELL_SHOW + 1)
        cell = _cell_html(C.render_page("TOK", view_raw="month", today=TODAY))
        assert len([b for b in _blocks(cell) if b[1]]) == 2
        assert '<span class="mo">+2건</span>' in cell

    def test_접힌_블록도_같은_드래그_손잡이를_그대로_갖는다(self):
        """지우는 게 아니라 숨긴다 — 한 번 펴면 드래그 계약에 구멍이 없다."""
        ids = _seed(C.CELL_SHOW + 3)
        cell = _cell_html(C.render_page("TOK", view_raw="month", today=TODAY))
        for i in ids:
            assert f'data-url="/issues/{i}/date"' in cell
        assert cell.count("data-caldrag") == C.CELL_SHOW + 3

    def test_토글이_붙은_블록은_바깥_래퍼에_표식이_붙는다(self):
        """`.ev` 에만 붙이면 완료/마감빼기 토글 두 개가 빈 줄로 남는다."""
        _seed(C.CELL_SHOW + 2)
        cell = _cell_html(C.render_page("TOK", view_raw="month", today=TODAY))
        assert '<div class="evwrap more">' in cell
        # 래퍼가 숨는 그 줄엔 토글도 함께 들어 있다
        i = cell.index('<div class="evwrap more">')
        assert "evtog" in cell[i:cell.index("</div>", cell.index("</form>", i))]

    def test_남기는_것은_by_day_순서의_앞이다(self):
        """마일스톤 ◆ → 약속 ● → 밀린 ↷ → 마감 ○ → 완료 ✓. 새 규칙을 만들지
        않는다 — 앞을 남기는 것이 곧 "바로 할 것이 위"다."""
        conn = tracker.connect()
        tracker.create(conn, "마감 하나", due=DAY, size="M")
        tracker.create(conn, "마감 둘", due=DAY, size="M")
        tracker.create(conn, "마감 셋", due=DAY, size="M")
        pid = tracker.create(conn, "약속", promised=DAY, due=DAY, size="M")
        conn.close()
        cell = _cell_html(C.render_page("TOK", view_raw="month", today=TODAY))
        first = cell[:cell.index("more")]
        assert f'#{pid}' in first and "ev-pm" in first   # 약속이 살아남았다

    def test__cell_에_뷰_가드가_남아_있다(self):
        """`_cell` 의 상한은 월 칸의 계약이다(주·일 레인은 `render_page` 가 같은
        `_cap` 을 따로 쓴다 — `TestLaneCap`). **`_cell` 의 이 갈래는 운영에서 안
        돈다**(독립 리뷰 Minor) — `render_page` 는 주·일 뷰를 `cal_grid.time_grid` 로 보내므로
        `_cell` 은 월 뷰에서만 불린다. 그래도 `view` 가드를 두고 여기서 재는
        이유: `_cell` 은 뷰 인자를 받는 공용 부품이고, 주 뷰가 이 함수로 돌아오는
        날 상한이 조용히 따라붙는 것이 이 테스트가 막는 사고다."""
        import datetime
        items = [{"kind": "due", "date": DAY, "short": f"#{i}", "num": i,
                  "title": f"#{i} 일", "text": "일", "href": "", "url": "",
                  "field": "due", "mid": ""} for i in range(C.CELL_SHOW + 4)]
        d = datetime.date.fromisoformat(DAY)
        week = C._cell(d, items, d, "week", TODAY, C.SOURCE_ALL)
        assert " more" not in week and "evmore" not in week
        month = C._cell(d, items, d, "month", TODAY, C.SOURCE_ALL)
        assert " more" in month and "evmore" in month

    def test_집계는_접이와_무관하다(self):
        """조용한 절단 금지 — 머리 알약은 창 안 전부를 센다."""
        _seed(C.CELL_SHOW + 4)
        html = C.render_page("TOK", view_raw="month", today=TODAY)
        assert f'>{C.CELL_SHOW + 4}건</span>' in html


class TestWiring:
    def test_숨김은_바깥_요소_두_갈래_모두_잡는다(self):
        assert "display:none" in css_rule(
            C._CSS, ".calgrid.month .ev.more,.calgrid.month .evwrap.more")

    def test_펼친_칸은_두_갈래를_각자의_display_로_되돌린다(self):
        """`.evwrap` 은 flex 다 — block 으로 되돌리면 토글이 블록 아래로 떨어진다."""
        assert "display:block" in css_rule(
            C._CSS, ".calgrid.month .cell.all .ev.more")
        assert "display:flex" in css_rule(
            C._CSS, ".calgrid.month .cell.all .evwrap.more")

    def test_칩은_펴진_뒤에도_남아_되접는_손잡이가_된다(self):
        """독립 리뷰 I3 — 칩을 지우면 펼친 상태가 새로고침 전까지 고정되고, 펼친
        칸이 그 줄의 나머지 여섯 칸까지 함께 키운다(실측 84 → 157.41px). 칸엔
        트레이의 `details>summary` 같은 별도 손잡이가 없다."""
        _seed(C.CELL_SHOW + 2)
        cell = _cell_html(C.render_page("TOK", view_raw="month", today=TODAY))
        assert '<span class="mc">접기</span>' in cell
        assert 'aria-expanded="false"' in cell
        # 라벨은 CSS 가 고른다 — 서버는 펼침 상태를 모른다
        assert "display:none" in css_rule(C._CSS, ".calgrid.month .evmore .mc")
        assert "display:none" in css_rule(
            C._CSS, ".calgrid.month .cell.all .evmore .mo")
        assert "display:inline" in css_rule(
            C._CSS, ".calgrid.month .cell.all .evmore .mc")

    def test_배선은_토글이다(self):
        """한 방향(add)이면 되접을 길이 없다 — I3 의 수리가 여기 박혀 있다."""
        _seed(C.CELL_SHOW + 2)
        html = C.render_page("TOK", view_raw="month", today=TODAY)
        assert "classList.toggle('all')" in html
        assert "aria-expanded" in html
        assert ".classList.add('all')" not in html.split("data-cell-more")[-1]

    def test_칩은_ev_클래스_토큰을_안_쓴다(self):
        """`.calmain .ev` 는 라이브 게이트의 **데이터 지문**이고 `_JS` 의 셈이다
        — 칩이 그 토큰을 나눠 쓰면 지문이 흔들려 높이 A/B 가 통째로 건너뛴다."""
        _seed(C.CELL_SHOW + 2)
        html = C.render_page("TOK", view_raw="month", today=TODAY)
        assert 'class="evmore"' in html
        assert 'class="ev evmore"' not in html and 'class="evmore ev"' not in html

    def test_펼치기_배선이_페이지에_있다(self):
        _seed(C.CELL_SHOW + 2)
        html = C.render_page("TOK", view_raw="month", today=TODAY)
        assert "[data-cell-more]" in html and "classList.add('all')" in html

    def test_칩은_44px_블록에_안_걸린다(self):
        """`(pointer:coarse)` 44px 은 `.btn`·`.chip`·`summary` 를 잡는다 — 칩이
        그 이름을 쓰면 폰에서 칩 한 줄이 44px 이 되어 칸이 도로 자란다."""
        _seed(C.CELL_SHOW + 2)
        html = C.render_page("TOK", view_raw="month", today=TODAY)
        i = html.index('class="evmore"')
        tag = html[html.rindex("<", 0, i):html.index(">", i)]
        for name in ("btn", "chip", "pill"):
            assert name not in tag, tag


class TestLaneCap:
    """주·일 뷰 종일 레인 — 월 칸과 **같은 상한·같은 칩**이다(2026-09-02 사용자
    요청: "월을 기준으로 주,일 쪽도 동일한 UI로. 월 혼자만 달라").

    레인만의 위험이 하나 있다: 칸에 **종일 일정(구글)과 이슈 블록이 함께** 선다.
    상한은 앞을 남기므로 순서가 곧 "무엇이 살아남나" 다 — 독립 리뷰 I4 가 잡은
    자리이고, 그 전엔 종일 일정 4건이 그날 마감을 한 건도 안 남겼다.
    """

    # 레인 절은 **오늘 칸**을 쓴다 — 주 창은 이번 주 7칸이라 월 칸용 `DAY`
    # (창 밖일 수 있다)를 그대로 쓰면 레인이 비어 그물이 헛돈다.
    def _seed_allday(self, conn, n, day):
        import calsync
        tracker.setting_set(conn, "cal.work_id", "cal-x")
        for i in range(n):
            calsync.mark_local_new(conn, f"종일 {i}", f"{day}T00:00:00+09:00",
                                   f"{day}T23:59:59+09:00", allday=1)

    def test_열린_마감은_종일_일정에_밀려_사라지지_않는다(self):
        """독립 리뷰 I4 — 이 순서가 아니면 종일 일정이 앞자리를 다 먹는다."""
        conn = tracker.connect()
        self._seed_allday(conn, 5, TODAY)
        ids = [tracker.create(conn, f"마감 {i}", due=TODAY, size="M") for i in range(2)]
        conn.close()
        for view in ("week", "day"):
            html = C.render_page("TOK", view_raw=view, today=TODAY,
                                 off_raw="0")
            lane = html[html.index('class="alllane"'):html.index('class="timewrap"')]
            for i in ids:                      # 열린 마감 둘 다 **안 접힌다**
                at = lane.index(f'/issues/{i}/date')
                outer = lane.rindex("<div class=\"evwrap", 0, at)
                assert " more\"" not in lane[outer:at], f"{view}: #{i} 가 접혔다"
            # 종일 일정은 이슈 뒤에 선다
            assert lane.index(f'/issues/{ids[0]}/date') < lane.index("ev-fix")

    def test_완료는_종일_일정보다도_먼저_접힌다(self):
        """`by_day` 의 ◆→●→↷→○→✓ 를 레인까지 잇는다 — 끝난 일이 맨 뒤다."""
        conn = tracker.connect()
        self._seed_allday(conn, 2, TODAY)
        d = tracker.create(conn, "끝난 것", due=TODAY, size="M")
        tracker.update(conn, d, state="done")
        # done_at 은 tracker.update 가 실제 벽시계로 찍는다(시한폭탄 수리,
        # 2026-09-07) — TODAY 가 낀 주 렌더 창 안 고정 시각으로 덮어써야
        # 실제 날짜와 무관하게 초록이다.
        conn.execute("UPDATE issue SET done_at=? WHERE id=?",
                     (f"{TODAY}T09:00:00", d))
        conn.commit()
        for i in range(3):
            tracker.create(conn, f"마감 {i}", due=TODAY, size="M")
        conn.close()
        html = C.render_page("TOK", view_raw="week", today=TODAY)
        lane = html[html.index('class="alllane"'):html.index('class="timewrap"')]
        assert lane.index("ev-fix") < lane.index("ev-done")

    def test_상한은_종일_일정과_이슈를_함께_센다(self):
        """따로 세면 칸엔 6줄이 서는데 상한은 "4줄"이라고 말하는 거짓말이 된다."""
        conn = tracker.connect()
        self._seed_allday(conn, 3, TODAY)
        for i in range(3):
            tracker.create(conn, f"마감 {i}", due=TODAY, size="M")
        conn.close()
        html = C.render_page("TOK", view_raw="week", today=TODAY)
        lane = html[html.index('class="alllane"'):html.index('class="timewrap"')]
        blocks = _blocks(lane)               # 바깥 요소만(래퍼가 있으면 래퍼)
        assert len(blocks) == 6                              # 전부 그린다
        assert len([b for b in blocks if not b[1]]) == C.CELL_SHOW - 1
        assert len([b for b in blocks if b[1]]) == 6 - (C.CELL_SHOW - 1)
        assert f'>+{6 - (C.CELL_SHOW - 1)}건</span>' in lane
