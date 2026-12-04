"""간트 가로 확대 + 마감 놓기(이슈 #141).

이 파일의 단언은 **계약 속성**으로 짚는다(문자열이 아니라 `data-zoomer`·
`data-duedrag` 같은 마크업). `test_gantt_drag.py` 머리말이 정본인 이유와 같다 —
화면 문구만 짚은 단언은 기능을 통째로 지워도 통과한다.

라이브 실측(390px)이 이 판의 출발점이었다:
  /plan    42일·트랙 362px, 줌은 있으나 **휠뿐** — 폰엔 휠이 없다
  /roadmap 56일·트랙 640px 고정, 줌 없음, **주 날짜 라벨이 아예 없음**
"""
import datetime
import re

import issues
import plan
import roadmap
import tracker
import ui
from helpers import inline_assets


def _conn():
    return tracker.connect()


def _mk(conn, title="t", **kw):
    return tracker.create(conn, title, size=kw.pop("size", "M"), **kw)


TODAY = "2026-08-16"          # 일요일 — plan.window 는 08-03 부터 42일


def _plan_with_one_issue():
    """빈 DB 의 /plan 은 간트 대신 빈 상태를 낸다(이슈 #760 G3-11) — 확대 도구·
    창 좌표는 간트가 서야 있으므로, 간트를 재는 단언은 이슈 한 건을 심고 잰다."""
    conn = _conn()
    _mk(conn, "간트를 세울 일")
    conn.close()
    return plan.render_page("tok", today=TODAY)


def _zoomer(html):
    """페이지에서 `[data-zoomer]` 설정 태그 하나를 뽑아 속성 dict 로.

    **문자열 포함 검사를 쓰지 마라** — `ui.ZOOM_JS` 는 제 주석에 `data-zwheel="ctrl"`
    같은 예시를 들고 있고 그 JS 는 **모든 페이지에 실린다**. 그래서 `/plan` 에서도
    `'data-zwheel="ctrl"' in html` 이 참이 되어, 로드맵을 맨 휠로 되돌리는 변이가
    그물을 통과했다(변이 스윕 실측). 태그를 짚어야 한다."""
    i = html.index("<span class=\"ztools\"")
    tag = html[i:html.index(">", i)]
    return dict(re.findall(r'([a-z-]+)="([^"]*)"', tag))


# ── ① 공용 줌 엔진 ────────────────────────────────────────────────────────


def _sel(rule):
    """`}` 로 자른 조각에서 셀렉터만 꺼낸다 — 조각 머리에는 `<style>` 태그나
    직전 규칙의 잔재가 붙으므로 **마지막 줄**이 셀렉터다."""
    head = rule.split("{")[0]
    return head.strip().splitlines()[-1].strip() if head.strip() else ""


def _decls(css):
    """CSS 에서 `/* … */` 주석을 걷어낸다. **주석 안의 예시 문자열이 그물을
    속인다** — 이슈 #141 이 `ZOOM_JS` 주석의 `data-zwheel="ctrl"` 때문에 가짜
    초록을 냈고, 여기선 '핀치를 뺐다'고 설명하는 주석이 그 선언을 인용하는
    바람에 가짜 빨강을 냈다. 선언을 볼 거면 선언만 봐라."""
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)

class TestZoomTools:
    def test_config_rides_on_dom_not_in_js(self):
        """배율 설정은 DOM 이 싣는다 — JS 안에 화면별 상수를 박으면 두 화면의
        범위가 조용히 갈린다."""
        h = ui.zoom_tools("roadmap", zvar="--rz", wrap=".lane .trackwrap",
                          zmin=1, zmax=8, zdef=1, sync=True)
        assert 'data-zoomer="roadmap"' in h
        assert 'data-zvar="--rz"' in h
        assert 'data-zwrap=".lane .trackwrap"' in h
        assert 'data-zmin="1"' in h and 'data-zmax="8"' in h
        assert 'data-zdef="1"' in h
        assert 'data-zsync="1"' in h

    def test_sync_off_by_default(self):
        assert 'data-zsync="0"' in ui.zoom_tools("plan")

    def test_three_buttons(self):
        h = ui.zoom_tools("plan")
        for k in ("out", "in", "reset"):
            assert f'data-zoom="{k}"' in h

    def test_escapes_selector(self):
        assert "<b>" not in ui.zoom_tools("x", wrap="<b>")


class TestZoomJs:
    def test_shipped_on_every_page(self):
        assert ui.ZOOM_JS in inline_assets(ui.page("t", "b"))

    def test_scale_lands_on_document_root(self):
        """배율은 :root 에 꽂는다 — 특정 요소에 꽂으면 나중에 붙는 fragment
        트랙(로드맵 외부 일정)만 배율 1 로 남아 두 줄이 어긋난다."""
        assert "document.documentElement.style.setProperty(zvar" in ui.ZOOM_JS

    def test_pinch_is_gone(self):
        """핀치는 뺐다(이슈 #145). 폰 실기기에서 브라우저 기본 핀치줌과 경합해
        같은 동작이 어떤 때는 시간축을, 어떤 때는 페이지 전체를 키웠다 — 어느
        쪽이 될지 모르는 확대는 확대가 아니다. **잔재가 남으면 두 손가락이
        반쯤 우리 것이 되어 그 갈림이 되돌아온다.**"""
        js = _decls(ui.ZOOM_JS)      # 주석의 설명 문구가 그물을 물들이지 않게
        for t in ("pointerType", "Math.hypot", "pointerdown",
                  "pointermove", "pointercancel"):
            assert t not in js, t

    def test_boxes_hand_the_pinch_gesture_back(self):
        """`touch-action:pan-x pan-y` 는 핀치를 우리 것으로 채 오는 선언이다.
        핀치를 뺀 뒤에도 남겨 두면 두 손가락이 **아무 일도 안 하는** 상태가
        된다 — 트랙이 화면 대부분을 덮는 `/roadmap` 에선 그게 '핀치가 죽었다'
        는 새 신고다. 떼서 브라우저에 돌려준다. 단언은 **주석을 걷어낸 선언**
        에 건다(`_decls`)."""
        assert "touch-action:pan-x pan-y" not in _decls(plan._CSS)
        assert "touch-action:pan-x pan-y" not in _decls(roadmap._CSS)
        # 상자 자체가 사라진 걸 통과로 읽지 않는다 — 규칙은 있고 그 안에만
        # touch-action 이 없어야 한다(규칙 전문을 박으면 무해한 서식 변경에도
        # 빨개진다)
        for css, sel in ((plan._CSS, ".gwrap"), (roadmap._CSS, ".lane .trackwrap")):
            box = [r for r in _decls(css).split("}") if _sel(r) == sel]
            assert len(box) == 1, sel
            assert "overflow-x:auto" in box[0], box[0]
            assert "touch-action" not in box[0], box[0]

    def test_every_draggable_keeps_its_own_touch_action(self):
        """단, 끄는 것의 `touch-action` 은 **한 손가락 드래그 계약**이라 남는다
        — 핀치를 걷어내며 같이 지우면 끄는 순간 페이지가 스크롤돼 마감·기간·
        순서 놓기가 통째로 깨진다.

        `"touch-action:none" in css` 로는 못 지킨다 — `/plan` 엔 그 선언이
        **두 곳**(기간 손잡이·마감 마커)이라 한쪽을 지워도 초록이었다(변이
        스윕이 잡았다).

        판정 키는 `cursor:` 가 아니라 **드래그 표식**이다. `cursor` 로 잡으면
        표식만 있고 커서 선언이 없는 규칙(`.msbar[data-drag]`·유령 마커)이
        빠지고, 무엇보다 행 **순서** 드래그(`ui.CSS` 의 `.drag-h`)가 통째로
        안 걷힌다 — 독립 리뷰 I3 이 그 자리에서 `touch-action` 을 지우고
        전건 초록을 실증했다. 세 계약(마감·기간·순서)을 다 덮어야 한다."""
        MARKS = ("[data-drag]", "[data-duedrag]", ".hnd", ".drag-h")
        seen = []
        for css in (plan._CSS, roadmap._CSS, ui.CSS):
            for rule in _decls(css).split("}"):
                sel = rule.split("{")[0]
                if not any(k in sel for k in MARKS):
                    continue
                if "dragging" in sel:              # 끄는 **중** 표시일 뿐
                    continue
                if "touch-action" not in rule:     # 상위 규칙에서 상속받는 몫
                    continue
                assert "touch-action:none" in rule or "touch-action:pan-y" in rule, \
                    sel.strip()[:90]
                seen.append(sel.strip())
        # 마감·기간·순서 + 로드맵 마커 + msbar 띠
        assert len(seen) >= 5, seen
        assert any(".drag-h" in s for s in seen), "순서 드래그가 안 걷혔다"

    def test_the_wide_period_band_lets_the_page_scroll(self):
        """로드맵 기간 띠(`.msbar`)는 **점이 아니라 띠**다 — 폭이
        `(span[1]-span[0])/days` 라 트랙 폭의 대부분을 덮을 수 있는데 높이는
        52px 트랙 안의 10px 다. 거기에 `touch-action:none` 이 걸리면 그 줄
        위에 손가락을 얹는 순간 **세로 페이지 스크롤이 죽는다**.

        이 규칙은 #141 의 주석 사고로 파서가 버려 온 탓에 여태 실효된 적이
        없었고, 이 판이 주석을 고치며 **처음으로 걸린다**(독립 리뷰 I2). 끄는
        방향은 가로뿐이므로 세로는 브라우저에 준다."""
        band = [r for r in _decls(roadmap._CSS).split("}")
                if ".msbar[data-drag]" in r.split("{")[0]]
        assert len(band) == 1, band
        assert "touch-action:pan-y" in band[0], band[0]

    def test_buttons_are_the_phone_zoom_interface(self):
        """폰엔 휠이 없고 핀치도 이제 없다 — **버튼이 폰의 유일한 확대
        수단**이다. 두 화면 모두에서 실제로 그려져야 한다(엔진에만 있고
        화면이 안 부르면 폰에선 확대 수단이 0 이 된다)."""
        for html in (_plan_with_one_issue(),
                     roadmap.render_page(token="tok")):
            for k in ("in", "out", "reset"):
                assert f'data-zoom="{k}"' in html, k

    def test_zoom_keeps_grabbed_point(self):
        """잡은 지점을 붙든 채 커진다 — 가운데 기준이면 보던 주가 매번 튄다."""
        assert "(w.scrollLeft+cx)/z*nz-cx" in ui.ZOOM_JS

    def test_persists_scale(self):
        assert "localStorage.setItem(key" in ui.ZOOM_JS
        assert "localStorage.getItem(key)" in ui.ZOOM_JS

    def test_out_of_range_stored_value_falls_back(self):
        """저장값이 범위 밖이면(설정이 바뀐 뒤) 기본값으로 — 안 접으면 화면이
        영영 못 쓰는 배율로 열린다."""
        assert "if(!(z>=zmin&&z<=zmax))z=zdef;" in ui.ZOOM_JS

    def test_horizontal_swipe_is_pan_not_zoom(self):
        assert "!e.deltaY" in ui.ZOOM_JS

    def test_runs_at_body_end_not_in_head(self):
        """head 에서 돌면 `[data-zoomer]` 조회가 null 이라 두 화면의 줌이
        통째로 죽는데 포함 검사만 하는 그물은 초록이다(독립 리뷰 h-4)."""
        html = inline_assets(ui.page("t", "b"))
        assert html.index(ui.ZOOM_JS) > html.index("<body>")

    def test_button_zoom_is_clamped_at_runtime_too(self):
        """로드 경로 폴백만 있으면 ＋ 를 계속 눌러 zmax 를 넘어 달아난다
        (독립 리뷰 h-6)."""
        assert "Math.min(zmax,Math.max(zmin,z*f))" in ui.ZOOM_JS

    def test_sync_only_reacts_to_the_configured_boxes(self):
        """capture 로 받는 scroll 은 **모든** 요소의 것이 온다 — 선택자 대조를
        빼면 아무 스크롤이나 상자들을 끌고 다닌다(독립 리뷰 h-5)."""
        assert "t.matches(sel)" in ui.ZOOM_JS

    def test_late_boxes_are_pulled_to_the_current_offset(self):
        """fragment 트랙은 SWR 로 나중에·다시 꽂히고 scrollLeft 0 에서 시작한다
        — 확대해 6주차를 보던 화면에 1주차를 보는 줄이 끼어든다(리뷰 I3)."""
        assert "MutationObserver" in ui.ZOOM_JS
        assert "box[k].scrollLeft=sx" in ui.ZOOM_JS

    def test_sync_lock_survives_the_async_scroll_echo(self):
        """`scrollLeft` 대입은 scroll 을 **동기로** 안 낸다 — 같은 tick 에서
        푸는 lock 은 아무것도 안 막으면서 안전해 보이게 만든다(리뷰 I4)."""
        assert "requestAnimationFrame||setTimeout" in ui.ZOOM_JS

    def test_scroll_sync_uses_capture(self):
        """scroll 은 버블하지 않는다 — capture 로 받아야 상자들이 묶인다."""
        assert "document.addEventListener('scroll'" in ui.ZOOM_JS
        assert "},true);" in ui.ZOOM_JS


# ── ② /plan — 공용 엔진 이관 + 마감 놓기 ──────────────────────────────────

class TestPlanZoom:
    def test_uses_shared_engine_not_its_own(self):
        html = _plan_with_one_issue()
        assert 'data-zoomer="plan"' in html
        assert 'data-zvar="--z"' in html
        # 옛 화면 전용 줌 IIFE 의 흔적이 남아 있으면 배율이 두 곳에서 갈린다
        assert "localStorage.planZoom" not in plan._JS

    def test_scale_range_is_pinned_at_the_call_site(self):
        """`TestZoomTools` 가 짚는 값은 그 테스트가 직접 넘긴 인자라 운영
        호출부를 전혀 안 지킨다 — `zdef` 를 0.1 로 바꿔도 초록이었다
        (독립 리뷰 h-3)."""
        z = _zoomer(_plan_with_one_issue())
        assert (z["data-zmin"], z["data-zmax"], z["data-zdef"]) == ("1", "8", "1.5")
        z = _zoomer(roadmap.render_page(token="tok"))
        assert (z["data-zmin"], z["data-zmax"], z["data-zdef"]) == ("1", "8", "1")
        assert z["data-zsync"] == "1"

    def test_plain_wheel_zoom_stays_on_plan_only(self):
        """맨 휠 확대는 그 상자 위에서 페이지 세로 스크롤을 막는다. `/plan` 은
        상자가 카드 하나라 종전 계약(맨 휠)을 지키고, `/roadmap` 은 레인이
        화면 세로를 거의 다 덮으므로 Ctrl 을 요구한다(독립 리뷰 C2)."""
        assert _zoomer(_plan_with_one_issue())["data-zwheel"] \
            == "always"
        assert _zoomer(roadmap.render_page(token="tok"))["data-zwheel"] == "ctrl"

    def test_engine_actually_honours_the_wheel_gate(self):
        """설정만 있고 엔진이 안 보면 아무것도 안 막는다."""
        assert "d.zwheel==='ctrl'&&!(e.ctrlKey||e.metaKey)" in ui.ZOOM_JS

    def test_gantt_carries_window_coordinates(self):
        """마감 놓기가 **절대 날짜**를 만드는 자 — 없으면 좌표를 날짜로 못 옮긴다."""
        html = _plan_with_one_issue()
        m = re.search(r'<div class="gantt" data-start="([\d-]+)"'
                      r' data-days="(\d+)" data-token="([^"]*)"', html)
        assert m, "gantt 에 창 좌표·토큰이 없다"
        assert m.group(1) == "2026-08-03" and m.group(2) == "42"
        assert m.group(3) == "tok"


class TestPlanDueMark:
    def test_due_marker_is_draggable_and_shows_the_date(self):
        conn = _conn()
        a = _mk(conn, "마감 있는 일", due="2026-08-20")
        conn.close()
        html = plan.render_page("tok", today=TODAY)
        assert f'data-duedrag="1" data-rid="{a}"' in html
        # 폰엔 hover 가 없다 — 날짜가 **글자로도** 나와야 "언제까지"가 읽힌다
        assert '<span class="gduelab"' in html and ">8/20<" in html

    def test_row_without_due_gets_a_ghost_to_grab(self):
        """빈 자리로 두면 "여기를 끌면 마감이 정해진다"를 화면이 말 못 한다."""
        conn = _conn()
        a = _mk(conn, "마감 없는 일")
        conn.close()
        html = plan.render_page("tok", today=TODAY)
        assert f'<b class="gmark du ghost" data-duedrag="1" data-rid="{a}"' \
            in html

    def test_ghost_disappears_once_due_is_set(self):
        conn = _conn()
        a = _mk(conn, "마감 생김", due="2026-08-20")
        conn.close()
        html = plan.render_page("tok", today=TODAY)
        assert f'ghost" data-duedrag="1" data-rid="{a}"' not in html

    def test_unscheduled_rows_can_also_set_a_due(self):
        """편성 안 된 행에도 마감은 정할 수 있어야 한다 — 막대가 없으니 유령은
        오늘 자리."""
        conn = _conn()
        a = _mk(conn, "보류 건")
        tracker.update(conn, a, state="hold")
        conn.close()
        html = plan.render_page("tok", today=TODAY)
        assert "일정 미지정" in html
        assert f'ghost" data-duedrag="1" data-rid="{a}"' in html

    def test_done_rows_are_not_draggable(self):
        """끝난 일의 마감을 드래그로 바꾸는 건 조작이 아니라 사고다."""
        conn = _conn()
        d = _mk(conn, "끝난 일", due="2026-08-10")
        tracker.update(conn, d, state="done")
        conn.close()
        html = plan.render_page("tok", today=TODAY)
        assert "끝난 것(실적)" in html
        assert f'data-duedrag="1" data-rid="{d}"' not in html

    def test_ghost_clears_the_resize_handle_at_every_scale(self):
        """막대 끝엔 기간 조정 손잡이가 이미 산다(막대 밖 6px 까지가 탭 영역).
        분리를 **일수로 잡으면 배율에 비례**하므로 확대를 줄이면 같은 간격이
        손잡이 안으로 들어온다 — 좁은 막대의 손잡이가 영영 안 잡히고, 그
        자리에서 손을 떼면 엉뚱한 마감이 저장된다(독립 리뷰 I2). 그래서
        오프셋은 **픽셀**이고, 그 값이 손잡이 기하에서 역산된다."""
        gap = plan.GHOST_OFFSET_PX - plan.GHOST_PAD_PX - plan.HND_OUTSIDE_PX
        assert gap >= 7.0, f"유령과 손잡이 사이 여유가 {gap}px 뿐이다"

    def test_markers_are_not_shifted_off_their_own_date(self):
        """절대배치 + translateX(-50%) 요소의 박스 중심은 `left + margin-left`
        다. 탭 영역을 넓히려고 가로 음수 마진을 걸면 마커가 제 날짜에서 그만큼
        왼쪽으로 밀린다 — 실측으로 `/plan` 마감 ○ 는 day 0.50 자리에서 day
        −0.31 에, `/roadmap` 의 ◆·●·○ 는 전부 0.53일 왼쪽에 서 있었다.
        padding 은 중심 기준으로 양쪽을 키우므로 안 민다."""
        for css, sels in ((plan._CSS, (".gmark[data-duedrag]",
                                       ".gmark.ghost[data-duedrag]")),
                          (roadmap._CSS, (".track [data-drag]",))):
            for sel in sels:
                i = css.index(sel + "{")
                rule = css[i:css.index("}", i)]
                m = re.search(r"margin:\s*(-?[\d.]+px)\s+(-?[\d.]+px)", rule)
                if m:
                    assert not m.group(2).startswith("-"), \
                        f"{sel} 의 가로 마진이 음수다 — 마커가 날짜에서 밀린다"
                m = re.search(r"margin-left:\s*(-?[\d.]+px)", rule)
                if m:
                    assert not m.group(1).startswith("-"), \
                        f"{sel} 의 margin-left 가 음수다"

    def test_ghost_offset_is_pixels_so_zoom_cannot_close_it(self):
        """`left` 가 순수 % 면 배율이 간격을 먹는다 — calc(% + px) 여야 한다."""
        row = {"id": 9, "created": "2026-08-04T00:00:00", "due": None}
        marks = plan._lifecycle_marks(
            row, datetime.date(2026, 8, 3), 42, 5.0, 9.0, "",
            due_drag=True, ghost_at=9.0)
        m = re.search(r'ghost"[^>]*style="left:calc\(([\d.]+)% \+ ([\d.]+)px\)"',
                      marks)
        assert m, "유령 좌표가 calc(% + px) 가 아니다"
        assert float(m.group(2)) == plan.GHOST_OFFSET_PX
        bar = re.search(r'class="gbar[^"]*"[^>]*style="left:([\d.]+)%;'
                        r'width:([\d.]+)%', marks)
        assert bar
        assert float(m.group(1)) >= float(bar.group(1)) + float(bar.group(2))

    def test_due_label_follows_the_marker_while_dragging(self):
        """○ 는 8/30 위, 글자는 8/20 위 — 화면이 두 날짜를 동시에 말하면 안
        된다(독립 리뷰 I1). 로드맵 TRACKDRAG 의 data-move 와 같은 태도."""
        conn = _conn()
        a = _mk(conn, "마감 있는 일", due="2026-08-20")
        conn.close()
        html = plan.render_page("tok", today=TODAY)
        assert f'data-lab="due{a}"' in html
        assert f'<span class="gduelab" data-key="due{a}"' in html
        assert "if(g.lab){g.lab.style.left=pc;" in plan._JS
        assert "lab:lab," in plan._JS

    def test_tap_in_place_neither_saves_nor_reloads(self):
        """폰에서 ○ 를 눌러 title 을 읽으려던 손가락이 페이지를 새로 고치게
        두지 않는다(독립 리뷰 M4) — TRACKDRAG 의 `if(!s.delta)return` 과 같다."""
        assert "s.day===s.day0" in plan._JS
        conn = _conn()
        a = _mk(conn, "마감 있는 일", due="2026-08-20")
        conn.close()
        # 현재 값은 마커가 싣는다 — 없으면 JS 가 '안 바뀌었다'를 판정 못 한다
        html = plan.render_page("tok", today=TODAY)
        assert f'data-lab="due{a}" data-day="17"' in html   # 08-20 − 08-03

    def test_ghost_is_clamped_into_the_window(self):
        """창 밖으로 튄 유령은 잡을 수 없다 — 좌표는 [0, days] 로 접는다."""
        marks = plan._lifecycle_marks(
            {"id": 9, "created": "2026-08-04T00:00:00", "due": None},
            datetime.date(2026, 8, 3), 42, None, None, "",
            due_drag=True, ghost_at=999.0)
        m = re.search(r'ghost"[^>]*style="left:calc\(([\d.]+)%', marks)
        assert m and float(m.group(1)) == 100.0


class TestPlanDueDragJs:
    def test_sends_an_absolute_date_not_a_delta(self):
        """값이 **없는** 마감을 새로 놓는 동작은 delta 로 표현할 수 없다."""
        assert "&field=due&date=" in plan._JS
        assert "'/issues/'+s.el.dataset.rid+'/date'" in plan._JS

    def test_day_comes_from_the_real_track_width(self):
        """줌이 폭을 바꾸므로 서버가 내려준 % 를 역산하면 배율마다 다른 날짜가
        나온다."""
        assert "track.getBoundingClientRect()" in plan._JS
        assert "(clientX-r.left)/r.width*days" in plan._JS

    def test_day_is_clamped_to_the_window(self):
        assert "Math.min(Math.max(d,0),days-1)" in plan._JS

    def test_success_needs_status_and_body(self):
        """이 앱은 오류도 200 HTML 로 낸다 — 상태코드만 보면 실패가 성공이 된다."""
        assert plan._JS.count("!r.ok||t.trim()!=='ok'") == 2

    def test_primary_button_only(self):
        assert "if(g||e.button||e.isPrimary===false)return;" in plan._JS

    def test_abort_backstop_restores_position(self):
        """pointerup 이 삼켜지는 경로가 남으면 상태가 영구히 남아 드래그가
        통째로 막힌다."""
        assert "window.addEventListener('contextmenu',abort)" in plan._JS
        assert "window.addEventListener('blur',abort)" in plan._JS
        assert "s.el.style.left=s.left0;" in plan._JS

    def test_blur_backstop_does_not_eat_a_live_drag(self):
        """마커를 창 밖으로 끌면 blur 가 오는 브라우저가 있다 — 390px 폰
        뷰포트에서 창 오른쪽 끝을 넘기는 순간 드래그가 조용히 취소돼 저장이
        안 됐다(라이브 실측). 포인터를 아직 잡고 있으면 살아 있는 드래그다.
        두 화면 다 같은 백스톱을 들고 있으므로 같은 가드를 건다."""
        for js in (plan._JS, ui.TRACKDRAG_JS):
            assert "hasPointerCapture(s.pid)" in js
            # 가드는 상태를 지우기 **전에** 서야 한다 — 뒤에 서면 이미 늦다
            i = js.index("function abort()")
            body = js[i:js.index("}", js.index("s.tip.remove();", i))]
            assert body.index("hasPointerCapture") < body.index("g=null")

    def test_tip_is_removed_on_every_exit(self):
        """칩을 남기면 화면에 붙박이 딱지가 쌓인다 — drop·cancel·abort 세 갈래.

        취소 갈래는 이슈 #149 가 `drop` 에서 갈라 낸 것이다(그전엔 두 갈래)."""
        assert plan._JS.count("s.tip.remove();") == 3


# ── ③ 서버 — 절대 날짜 갈래 ───────────────────────────────────────────────

class TestNormIsoDate:
    def test_normalizes(self):
        assert tracker.norm_iso_date("2026-08-25") == "2026-08-25"
        assert tracker.norm_iso_date(" 2026-08-25 ") == "2026-08-25"

    def test_rejects_non_dates(self):
        for bad in ("", None, "쓰레기", "2026-08", "8/25", "2026-13-01"):
            assert tracker.norm_iso_date(bad) is None

    def test_accepts_the_compact_iso_form_by_normalizing_it(self):
        """3.11+ 의 `fromisoformat` 은 '20260825' 도 받는다. 저장값은 어차피
        정규화되므로 막지 않는다 — 화면은 항상 'YYYY-MM-DD' 를 보낸다."""
        assert tracker.norm_iso_date("20260825") == "2026-08-25"

    def test_rejects_absurd_years(self):
        """이 엔드포인트는 fetch 계약이라 화면 밖에서 오는 POST 를 전제한다 —
        '9999-12-31' 이 그대로 저장되면 이후 D-day·좌표 계산으로 흘러간다
        (독립 리뷰 I5). `shift_iso` 의 MAX_SHIFT 와 같은 자리."""
        assert tracker.norm_iso_date("9999-12-31") is None
        assert tracker.norm_iso_date("1900-01-01") is None
        assert tracker.norm_iso_date(f"{tracker.MIN_YEAR}-01-01") is not None
        assert tracker.norm_iso_date(f"{tracker.MAX_YEAR}-12-31") is not None

    def test_rejects_dates_that_do_not_exist(self):
        """형식 검사와 실재 검사가 한 번에 — '2026-02-30' 은 형식은 맞다."""
        assert tracker.norm_iso_date("2026-02-30") is None


class TestHandleDateAbsolute:
    def test_sets_a_due_that_was_empty(self):
        conn = _conn()
        a = _mk(conn, "마감 없음")
        conn.close()
        code, body, _ = issues.handle_date(
            a, {"field": ["due"], "date": ["2026-08-25"]})
        assert (code, body) == (200, "ok")
        conn = _conn()
        assert tracker.get(conn, a)["due"] == "2026-08-25"
        conn.close()

    def test_moves_an_existing_due(self):
        conn = _conn()
        a = _mk(conn, "마감 있음", due="2026-08-20")
        conn.close()
        assert issues.handle_date(
            a, {"field": ["due"], "date": ["2026-08-31"]})[0] == 200
        conn = _conn()
        assert tracker.get(conn, a)["due"] == "2026-08-31"
        conn.close()

    def test_rejects_a_bad_date(self):
        conn = _conn()
        a = _mk(conn, "t")
        conn.close()
        code, _, _ = issues.handle_date(
            a, {"field": ["due"], "date": ["오늘쯤"]})
        assert code == 400

    def test_rejects_both_contracts_at_once(self):
        """어느 쪽 의도인지는 서버가 고를 일이 아니다."""
        conn = _conn()
        a = _mk(conn, "t", due="2026-08-20")
        conn.close()
        code, _, _ = issues.handle_date(
            a, {"field": ["due"], "date": ["2026-08-25"], "delta": ["3"]})
        assert code == 400
        conn = _conn()
        assert tracker.get(conn, a)["due"] == "2026-08-20"   # 안 건드린다
        conn.close()

    def test_rejects_neither(self):
        conn = _conn()
        a = _mk(conn, "t")
        conn.close()
        assert issues.handle_date(a, {"field": ["due"]})[0] == 400

    def test_delta_contract_still_refuses_an_empty_field(self):
        """옛 trip-wire 유지 — 빈 값에 delta 를 더하면 화면에 없던 마커가 생긴다."""
        conn = _conn()
        a = _mk(conn, "마감 없음")
        conn.close()
        code, _, _ = issues.handle_date(
            a, {"field": ["due"], "delta": ["3"]})
        assert code == 400

    def test_delta_contract_still_shifts(self):
        conn = _conn()
        a = _mk(conn, "t", due="2026-08-20")
        conn.close()
        assert issues.handle_date(
            a, {"field": ["due"], "delta": ["3"]})[0] == 200
        conn = _conn()
        assert tracker.get(conn, a)["due"] == "2026-08-23"
        conn.close()

    def test_unknown_field_is_refused_before_anything_else(self):
        conn = _conn()
        a = _mk(conn, "t")
        conn.close()
        assert issues.handle_date(
            a, {"field": ["title"], "date": ["2026-08-25"]})[0] == 400

    def test_missing_issue_is_404(self):
        assert issues.handle_date(
            999999, {"field": ["due"], "date": ["2026-08-25"]})[0] == 404


# ── ④ /roadmap — 줌 이식 + 날짜 눈금 ──────────────────────────────────────

class TestRoadmapZoom:
    def test_tools_are_present_with_sync(self):
        html = roadmap.render_page(token="tok")
        assert 'data-zoomer="roadmap"' in html
        assert 'data-zvar="--rz"' in html
        assert 'data-zsync="1"' in html          # 레인들이 함께 움직인다
        assert 'data-zwrap=".lane .trackwrap"' in html

    def test_track_width_scales_with_the_variable(self):
        """배율 1 이 종전 폭 그대로여야 한다 — max(640px,100%) 가 그 자리."""
        assert "min-width:calc(var(--rz,1)*max(640px,100%))" in roadmap._CSS

    def test_week_labels_exist(self):
        """눈금선만 있고 날짜가 없어 마커가 언제인지 못 읽었다(390px 실측)."""
        html = roadmap.render_page(token="tok")
        assert 'class="track rscale"' in html
        assert html.count('class="rwk"') >= roadmap.WEEKS

    def test_scale_labels_match_the_window(self):
        start, end = roadmap.window("")
        h = roadmap._scale_track(start, end)
        assert h.count('class="rwk"') == roadmap.WEEKS
        assert f'{start:%-m/%-d}' in h
        last = start + datetime.timedelta(weeks=roadmap.WEEKS - 1)
        assert f'{last:%-m/%-d}' in h

    def test_scale_labels_sit_on_the_week_ticks(self):
        """라벨의 **문자열**만 보면 `7*k` → `7*k+1` 변이가 통과한다 — 눈금선에서
        어긋난 채 초록이다(독립 리뷰 h-7). 좌표를 재라."""
        start, end = roadmap.window("")
        days = (end - start).days
        h = roadmap._scale_track(start, end)
        lefts = [float(x) for x in re.findall(r'class="rwk" style="left:([\d.]+)%"', h)]
        assert len(lefts) == roadmap.WEEKS
        for k, got in enumerate(lefts):
            assert abs(got - (7 * k) * 100.0 / days) < 0.01

    def test_scale_is_wrapped_in_a_lane(self):
        """트랙 CSS 가 전부 `.lane .track` 하위 선택자라 이 클래스가 없으면
        position 이 안 걸려 라벨이 왼쪽에 줄줄이 붙는다(_cal_track 과 같은 함정)."""
        h = roadmap._scale_track(*roadmap.window(""))
        assert h.startswith('<div class="lane">')

    def test_zoom_buttons_win_by_specificity_not_by_order(self):
        """확대 버튼은 ◀▶ 보다 작아야 한다(라이브 캡처에서 커진 상태를 실측).
        이기는 근거는 **클래스 수**다 — `.rmnav .ztools .btn` 은 3개(0,3,0)로
        `.rmnav .btn`(0,2,0)를 이긴다. 순서에 기대면 규칙이 위로 옮겨지는
        순간 조용히 진다(그 전 판의 주석·테스트가 순서를 근거로 삼았던 것이
        틀렸다 — 독립 리뷰 M1)."""
        css = roadmap._CSS
        assert ".rmnav .ztools .btn{" in css
        def spec(sel):
            return sel.count(".")
        assert spec(".rmnav .ztools .btn") > spec(".rmnav .btn")

    def test_scale_rides_the_same_scroll_box(self):
        """눈금이 레인과 다른 상자면 확대할수록 어긋난다."""
        h = roadmap._scale_track(*roadmap.window(""))
        assert 'class="trackwrap"' in h
