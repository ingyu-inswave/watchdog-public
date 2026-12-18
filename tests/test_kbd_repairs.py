"""관제소 마우스 없이 쓰기(이슈 #780) — 늘 켜진 수리의 서버 계약과 마크업.

pytest 는 JS 를 문자열로만 잰다. 동작은 tests/live/keyboard-only.mjs 가 잰다
(spec 4.1·4.2)."""
import os
import re
import sys
from html.parser import HTMLParser

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "diff-report"))

import diff_report  # noqa: E402
import ui  # noqa: E402
from helpers import css_rule, media_block  # noqa: E402

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _js(name):
    with open(os.path.join(HERE, "web", name), encoding="utf-8") as f:
        return f.read()


# ---- 접기(spec 3f) ----------------------------------------------------------

def test_console_fold_checkbox_is_focusable_with_a_ring():
    tgl = css_rule(ui.CSS, ".tgl")
    assert "display:none" not in tgl
    assert "position:absolute" in tgl and "opacity:0" in tgl
    assert "top:" not in tgl and "left:" not in tgl       # 정적 자리(계획 「spec 과 다른 점」 2)
    assert "outline:2px solid var(--accent)" in css_rule(ui.CSS, ".tgl:focus-visible+.fh")


def test_blame_wide_media_hides_tgl_tab_stop():
    # 701px 이상은 띠가 늘 보여 토글이 할 일이 없다 — 라벨(.fh)이 숨는 것과
    # 짝 맞춰 체크박스(.tgl)도 숨어야, 링도 없고 효과도 없는 유령 tab-stop 이
    # 안 남는다(#780 리뷰 지적). 좁은 폭(이 블록 밖)은 기본 .tgl 그대로 살아
    # 오늘 동작(포커스 가능·Space 로 토글)을 지킨다 — 그건 위
    # test_console_fold_checkbox_is_focusable_with_a_ring 이 이미 잰다.
    #
    # `@media (min-width:701px){` 는 ui.CSS 에 두 번 있다(다른 규칙이 같은
    # 질의를 또 연다, 실측) — media_block() 은 첫 번째만 찾으므로 그 뒤부터
    # 다시 찾아 blame 이 실제로 사는 두 번째 블록을 잡는다. 안의 규칙(`.blame
    # .bl`·`.blame>.fh`)은 2칸 들여쓰기라 css_rule()의 앞머리 `\n` 단서가 안
    # 맞는다 — 이 블록의 기존 두 규칙도 같은 이유로 css_rule() 이 아니라
    # 문자열 포함으로 잰다(media_block 만 쓰는 파일 내 다른 용례와 같은 결).
    head = "@media (min-width:701px){"
    second = ui.CSS.index(head, ui.CSS.index(head) + 1)
    wide = media_block(ui.CSS[second:], head)
    assert ".blame>.tgl{display:none}" in wide


def test_report_fold_and_global_radios_are_focusable():
    css = diff_report.CSS
    assert ".tgl,.xg{display:none}" not in css
    assert "position:absolute" in css_rule(css, ".tgl,.xg")
    assert "outline:2px solid var(--accent)" in css_rule(css, ".tgl:focus-visible+.fh")
    for x in ("xdef", "xopen", "xclose"):
        assert f"#{x}:focus-visible~.allbar label[for={x}]" in css


def test_code_js_enter_on_fold_and_space_on_hit():
    js = _js("code.js")
    # 접기 Enter 는 코드 검색 칸이 없는 화면에서도 돌아야 한다 — 첫 IIFE 가 #codeq 가드보다 앞이다.
    assert js.index("classList.contains('tgl')") < js.index("getElementById('codeq')")
    assert "e.key!==' '" in js and "a.hit" in js


def test_keys_js_checkbox_and_radio_are_not_editing():
    # inEdit 의 예외 식 전체를 그 함수 안에서 잰다(최종 리뷰 I4) — 정규식 글자만 보면 태그 비교를 깨는 변이
    # ('INPUT' → 'input')가 산다. 동작은 흐름 9-1a(닫힌 #mtog 에서 Esc 를 눌러도 포커스가 남는다)가 잰다.
    # 판정은 늘 실리는 키 바탕의 isEdit 로 옮겼고(#2345 판단 28) keys.js inEdit 는 그것을 부른다.
    js = _js("kbdbase.js")
    body = js[js.index("function isEdit(t){"):js.index("function linkOf(")]
    assert "return !(el.tagName==='INPUT'&&/^(checkbox|radio)$/i.test(el.type||''));" in body
    assert "function inEdit(e){return K0.isEdit(e.target);}" in _js("keys.js")


# ---- 툴팁과 편집 토글(spec 3g, 3f) -------------------------------------------

def test_tooltip_shows_on_focus_and_hides_with_tipoff():
    css = ui.CSS
    assert "display:block" in css_rule(css, "[data-tip]:focus-visible::after")
    assert "display:none" in css_rule(css, "[data-tip].tipoff::after")
    # 같은 특이도라 뒤에 와야 이긴다
    assert css.index("[data-tip]:focus-visible::after") < css.index("[data-tip].tipoff::after")


def test_edit_toggle_ring_and_tip_follow_the_label():
    css = ui.CSS
    assert "outline:2px solid var(--accent)" in css_rule(
        css, '.edittog:focus-visible~.pane label[for^="edittog"]')
    assert "display:block" in css_rule(
        css, '.edittog:focus-visible~.pane label[for^="edittog"][data-tip]:not(.tipoff)::after')


def test_tip_js_esc_marks_tipoff_without_consuming():
    js = _js("tip.js")
    assert "tipoff" in js and "focusout" in js
    esc = js[js.index("'Escape'"):]
    assert "preventDefault" not in esc[:200]      # 툴팁 숨김은 창 닫기가 아니다


def test_three_tip_spans_take_focus():
    # 셋째(회의록 목록의 `pill ok`)는 meetings 플러그인의 `tests/test_meetings_ux.py` 가 잰다(판 E).
    import issues
    for mod, needle in ((issues, '<span class="logsrc" tabindex="0"'),
                        (issues, '<span class="srcdot" tabindex="0"')):
        with open(mod.__file__, encoding="utf-8") as f:
            assert needle in f.read(), needle


# ---- 행 메뉴 키(spec 3i) -----------------------------------------------------

def test_rowmenu_keys_contract():
    js = _js("rowmenu.js")
    for needle in ("'ArrowDown'", "'ArrowUp'", "'Home'", "'End'", "'Escape'", "'Tab'",
                   "SELECT", "window._reorder", "preventScroll"):
        assert needle in js, needle


def test_rowmenu_fits_the_visible_screen_contract():
    """행 메뉴는 보이는 화면 안에 선다(이슈 #20551) — 실제 배치는 `tests/live/rowmenu-fit.mjs` 가 재고, 여기는 걸린 고리만 본다."""
    js = _js("rowmenu.js")
    # 칠하기 전에 맞춘다(toggle 은 늦다) · 창 크기가 바뀌어도 · 폰 하단 탭·＋·조수·저장 줄 위로
    assert "attributeFilter:['open']" in js and "addEventListener('resize'" in js
    assert "each('nav,label.fabmain,.secbtn,.mm-bar'" in js
    # 항목으로 옮기는 초점은 모두 `go`(초점 + 보이게)를 거친다 — 맨 focus 는 ⋯ 로 돌아가는 자리뿐이다
    assert js.count("go(d,list[") == 2 and "if(f)go(t,f);" in js
    assert "list[n].focus(" not in js
    # 숨은 항목은 초점을 못 받아 End·한 바퀴가 거기서 멈춘다
    assert "!b.closest('[hidden]')" in js


def test_keys_js_leaves_row_menus_to_rowmenu_js():
    js = _js("keys.js")
    assert "closeMenus" not in js
    assert ".rmenu button:not([disabled])" in js


# ---- 순서 바꾸기(spec 3d) ----------------------------------------------------

import tracker  # noqa: E402
from helpers import LiveConsole  # noqa: E402


def _issues(n=3):
    c = tracker.connect()
    ids = [tracker.create(c, f"일 {i}", size="S") for i in range(n)]
    c.commit()
    c.close()
    return ids


def test_move_items_markup():
    for d in ("up", "down", "top", "bottom"):
        assert f'data-mv="{d}"' in ui.MOVE_ITEMS
    assert ui.MOVE_ITEMS.count('<button type="button" class="mi"') == 4


def test_issue_menu_has_move_items_only_unfiltered():
    _issues()
    with LiveConsole() as lc:
        code, html = lc.get("/issues?view=list")       # 맨 /issues 는 작업 흐름(#1082)
        assert code == 200 and html.count('data-mv="up"') == 3
        code, html = lc.get("/issues?state=open")
        assert code == 200 and 'data-mv=' not in html


def test_reorder_js_exports_and_announces():
    js = _js("reorder.js")
    for needle in ("window._reorder={move:move,sync:sync}", "aria-live", "data-reorder-reload",
                   "kbd.focusRid", "button[data-mv]"):
        assert needle in js, needle


def test_keys_js_alt_arrows_call_reorder():
    js = _js("keys.js")
    assert "[data-reorder] .row[data-rid]" in js and "window._reorder.move" in js


# ---- 라운드1 리뷰 대응(#780 task-6 fix round 1) ------------------------------

def test_rowmenu_toggle_falls_back_to_summary_when_no_active_item():
    """/plan 구획이 행 하나뿐이면 옮기기 넷이 전부 disabled 라 items(t) 가 빈다 —
    그때 포커스를 남의 자리(disabled 버튼)에 버려 두지 않고 ⋯로 보낸다(T6-a 후속,
    controller ruling 3)."""
    js = _js("rowmenu.js")
    assert "else if(s&&a!==s)s.focus({preventScroll:true});" in js


def test_reorder_js_announces_after_reload_restore():
    """data-reorder-reload 목록(send() 가 늘 reload)은 move() 의 say() 가 못 뜬다 —
    다시 그린 뒤 포커스를 되돌리는 자리에서 같은 문구를 내야 한다(controller
    ruling 2, spec 3d 단계 4·5)."""
    js = _js("reorder.js")
    restore = js[js.index("sessionStorage.getItem('kbd.focusRid')"):]
    assert "focusRow(fx);" in restore
    assert "var ps=peers(fx);" in restore
    assert "say(ps.length+'개 중 '+(ps.indexOf(fx)+1)+'번째');" in restore


def test_reorder_js_skips_send_after_reload_has_started():
    """reload 로 향한 chain 링크 뒤의 대기 링크는 send() 를 다시 안 부른다 — 안
    그러면 곧 사라질 페이지에 중복 alert 나 뒤늦은 저장이 남는다(controller
    ruling 4, 리뷰 Minor 3)."""
    js = _js("reorder.js")
    assert "var reloading=false;" in js
    assert js.count("reloading=true;location.reload();return false;") == 3
    assert "return reloading?false:send(r,order(),'',0);" in js


def test_reorder_js_move_closes_the_open_menu_before_refocusing():
    """Alt+↑/↓ 를 연 메뉴 안에서 눌러도 옮긴 행의 메뉴가 낡은 disabled 를 인 채
    열려 있지 않게 닫는다(controller ruling 5, 리뷰 Minor 2)."""
    js = _js("reorder.js")
    mv = js[js.index("function move(r,dir){"):js.index("function sync(d){")]
    assert "r.querySelector('details.rowmenu[open]')" in mv
    assert "od.removeAttribute('open');" in mv
    assert mv.index("removeAttribute('open')") < mv.index("focusRow(r);")


def test_reorder_js_peers_reuses_bucket_no_duplicate_section_walk():
    """구획 계산은 bucket() 한 곳뿐 — sectOf 같은 중복 걷기를 또 두지 않는다
    (controller ruling 6, 리뷰 Minor 1)."""
    js = _js("reorder.js")
    assert "sectOf" not in js
    assert "function peers(r){\n    var s=bucket(r);\n    return rows().filter(" in js


# ---- /plan(spec 3d·3e) ------------------------------------------------------

def test_plan_queue_row_has_menu_period_form_and_reload_marker():
    c = tracker.connect()
    iid = tracker.create(c, "계획 일", size="S")
    c.commit()
    c.close()
    with LiveConsole() as lc:
        # 달력 보기가 등록되면 맨 `/plan` 은 「주」로 연다(#2348 판 3) — 간트 행 시험은 간트 보기를 연다
        code, html = lc.get("/plan?view=gantt")
    assert code == 200
    assert 'data-reorder-reload="1"' in html
    # action 단언은 form class="pdays" 로 좁힌다(#780 T7-h, 리뷰 Minor 7) —
    # 「제외」 버튼도 같은 action 을 써서 문자열만 보면 그 폼 없이도 참이 된다.
    assert f'<form class="pdays" method="post" action="/issues/{iid}/sched">' in html
    assert 'name="days"' in html and 'step="0.25"' in html
    assert 'required' in html   # T7-d — 빈 칸 Enter 가 400 으로 새지 않게
    assert f'aria-label="계획 기간(일) #{iid}"' in html
    assert f'aria-label="순서 옮기기 #{iid}"' in html   # T7-g — ⋯ 도 행 번호를 싣는다
    assert 'data-mv="up"' in html and "window._rowmenu" in html
    # 기간 폼이 간트 주소 back 을 싣는다(spec 4.1, 최종 리뷰 m3) — 없으면 저장이 302 대신 평문으로 끝난다. 맨 `/plan` 은
    # 판 3 부터 기억한 보기라 `view=gantt` 를 싣는다(#2348 판 3 최종 리뷰 Important 1).
    # 「제외」·「✋해제」 폼도 같은 hidden 을 가지므로 form.pdays 안으로 좁혀 잰다.
    pdays = re.search(rf'<form class="pdays" method="post" action="/issues/{iid}/sched">(.*?)</form>', html, re.S)
    assert pdays and '<input type="hidden" name="back" value="/plan?view=gantt">' in pdays.group(1)


def test_plan_days_input_prefill_value_or_placeholder():
    """수동 기간이 있으면 value=, 없으면 placeholder 만(#780 T7-h, 리뷰 Minor 7)."""
    c = tracker.connect()
    manual_id = tracker.create(c, "수동 기간 행", size="S")
    auto_id = tracker.create(c, "자동 기간 행", size="S")
    c.commit()
    assert tracker.set_plan_days(c, manual_id, 3.0)
    c.close()
    with LiveConsole() as lc:
        code, html = lc.get("/plan?view=gantt")
    assert code == 200
    manual_tag = re.search(
        rf'<input[^>]*aria-label="계획 기간\(일\) #{manual_id}"[^>]*>', html)
    assert manual_tag and 'value="3"' in manual_tag.group(0)
    auto_tag = re.search(
        rf'<input[^>]*aria-label="계획 기간\(일\) #{auto_id}"[^>]*>', html)
    assert auto_tag and 'value=' not in auto_tag.group(0)
    assert 'placeholder="' in auto_tag.group(0)


def test_plan_off_row_has_no_period_form_or_menu():
    """일정 미지정(hold) 행엔 계획 기간 칸도 옮기기 메뉴도 없다(#780 T7-h,
    리뷰 Minor 7) — plan.py 의 off 행 act 는 _sched_btn 하나뿐이다."""
    c = tracker.connect()
    iid = tracker.create(c, "보류 이슈", size="S")
    c.commit()
    assert tracker.update(c, iid, state="hold")
    c.close()
    with LiveConsole() as lc:
        code, html = lc.get("/plan?view=gantt")
    assert code == 200
    idx = html.index(f'/issues/{iid}?back=/plan%3Fview%3Dgantt')
    row_html = html[idx:idx + 800]
    assert 'class="pdays"' not in row_html
    assert 'class="rowmenu"' not in row_html


import datetime  # noqa: E402

import plan  # noqa: E402


def test_plan_ghost_stands_past_the_drawn_bar_on_coarse():
    """폰 폭(거친 포인터, 1179px 이하)에서 간트 막대는 18px 아래로 안 그려진다.
    그런데 유령 ○(마감 놓기)는 예상 끝(bar_r)에서 18px 뒤에 섰다 — 0.5일 막대는
    폰에서 3.6px 라 그려진 끝(과 그 끝의 기간 손잡이)이 bar_r 보다 14px 오른쪽이고,
    유령(z-index 2)이 손잡이 탭 영역 오른쪽 10px 을 덮었다. 태스크 7 이 거친
    포인터의 .rowact 를 64→110px 로 넓혀 트랙이 좁아지자 손잡이의 보이는 줄
    대부분이 덮여, 손잡이를 짚은 터치가 마감 끌기를 잡고 엉뚱한 마감을 저장했다
    (#780 gate3 track-drag [폰] 실측 — POST /issues/<id>/date).

    그래서 막대 바닥 폭은 plan.py 가 소유하고(폰 시트 그룹 바와는 #792 에서
    이름을 갈랐다 — .sgbar),
    막대 끝에 선 유령은 **그려진** 끝 뒤에 선다: max(bar_r, 막대 왼쪽 + 바닥 폭)
    + GHOST_OFFSET_PX. 오늘 자리로 접힌 유령(M5)은 그대로다."""
    rule = css_rule(plan._CSS, ".gbar")
    assert "min-width:var(--gbar-floor,0px)" in rule
    coarse = media_block(plan._CSS,
                         "@media (max-width:1179px) and (pointer:coarse){")
    assert ".gantt{--gbar-floor:18px}" in coarse

    row = {"id": 9, "created": "2026-08-04T00:00:00", "due": None}
    start = datetime.date(2026, 8, 3)
    marks = plan._lifecycle_marks(row, start, 42, 5.0, 5.5, "plan",
                                  plan_handle=True, dur=0.5, due_drag=True,
                                  ghost_at=5.5)
    bar = re.search(r'class="gbar[^"]*"[^>]*style="left:([\d.]+)%', marks)
    ghost = re.search(r'ghost"[^>]*style="left:calc\(max\(([\d.]+)%, ([\d.]+)% \+ '
                      r'var\(--gbar-floor, 0px\)\) \+ ([\d.]+)px\)"', marks)
    assert bar and ghost, marks
    assert float(ghost.group(1)) == round(5.5 / 42 * 100, 2)   # bar_r 는 그대로
    assert ghost.group(2) == bar.group(1)   # 손잡이가 사는 막대의 왼쪽
    assert float(ghost.group(3)) == plan.GHOST_OFFSET_PX

    # 막대가 창 끝을 넘어 오늘 자리로 접힌 유령 — 막대 끝이 아니므로 안 민다
    folded = plan._lifecycle_marks(row, start, 42, 30.0, 45.0, "plan",
                                   plan_handle=True, dur=8.0, due_drag=True,
                                   ghost_at=8.5)
    assert re.search(r'ghost"[^>]*style="left:calc\(20\.24% \+ 18px\)"', folded), folded


# ---- 마일스톤 날짜(spec 3e, D13) ----------------------------------------------

import pytest  # noqa: E402

import projects  # noqa: E402


def _f(**kw):
    return {k: [v] for k, v in kw.items()}


def _project():
    c = tracker.connect()
    pid = tracker.project_create(c, "kbd", "키보드")
    mid = tracker.milestone_add(c, pid, "첫 일정", "2026-10-10", "2026-10-01")
    c.commit()
    c.close()
    return pid, mid


def _ms(mid):
    c = tracker.connect()
    try:
        return dict(c.execute("SELECT start, due FROM project_milestone WHERE id=?",
                              (mid,)).fetchone())
    finally:
        c.close()


def test_dates_error_rules():
    assert tracker.milestone_dates_error("", "2026-10-10") == ""
    assert tracker.milestone_dates_error("2026-10-01", "2026-10-10") == ""
    assert tracker.milestone_dates_error("2026-10-10", "2026-10-10") == tracker.MS_ORDER_ERR
    assert tracker.milestone_dates_error("2026-10-11", "2026-10-10") == tracker.MS_ORDER_ERR
    assert tracker.milestone_dates_error("", "10/10") != ""
    assert tracker.milestone_dates_error("2026-02-30", "2026-10-10") != ""


def test_new_form_sets_both_and_redirects_with_back():
    _pid, mid = _project()
    code, body, loc = projects.handle_milestone_date(
        "kbd", _f(mid=str(mid), start="2026-10-02", due="2026-10-12", back="/projects/kbd"))
    assert (code, loc) == (200, "/projects/kbd")
    assert _ms(mid) == {"start": "2026-10-02", "due": "2026-10-12"}


def test_new_form_does_not_trust_the_back_value():
    """back 값은 믿지 않는다 — 돌아갈 곳은 이 프로젝트 화면 하나뿐이다(projects.py handle_milestone_date,
    최종 리뷰 m1). 밖 주소를 실어 보내도 302 는 이 프로젝트 화면이다."""
    _pid, mid = _project()
    code, _body, loc = projects.handle_milestone_date(
        "kbd", _f(mid=str(mid), due="2026-10-12", back="https://evil.example/"))
    assert (code, loc) == (200, "/projects/kbd")
    assert _ms(mid)["due"] == "2026-10-12"


def test_new_form_without_back_is_plain_ok_and_blank_start_clears():
    _pid, mid = _project()
    code, body, loc = projects.handle_milestone_date("kbd", _f(mid=str(mid), due="2026-10-20"))
    assert (code, body, loc) == (200, "ok", "")
    assert _ms(mid) == {"start": None, "due": "2026-10-20"}


def test_new_form_rejects_start_not_before_due():
    _pid, mid = _project()
    code, body, _loc = projects.handle_milestone_date(
        "kbd", _f(mid=str(mid), start="2026-10-10", due="2026-10-10"))
    assert code == 400 and body == tracker.MS_ORDER_ERR
    assert _ms(mid) == {"start": "2026-10-01", "due": "2026-10-10"}


def test_old_drag_shape_still_works():
    _pid, mid = _project()
    code, body, _loc = projects.handle_milestone_date(
        "kbd", _f(mid=str(mid), field="due", date="2026-10-15"))
    assert (code, body) == (200, "ok")


def test_add_path_takes_the_same_check():
    c = tracker.connect()
    pid = tracker.project_create(c, "kbd2", "둘")
    assert tracker.milestone_add(c, pid, "거꾸로", "2026-10-01", "2026-10-05") is None
    c.close()
    code, _body, loc = projects.handle_milestone_add(
        "kbd2", _f(label="거꾸로", due="2026-10-01", start="2026-10-05"))
    assert code == 400 and loc == ""


@pytest.mark.parametrize("reason,start,due", [
    ("마감 없음", "", ""),
    ("마감 형식", "", "10/10"),
    ("시작 형식", "10/10", "2026-10-10"),
    ("순서", "2026-10-10", "2026-10-10"),
])
def test_add_path_rejects_every_dates_error_reason_with_400(reason, start, due):
    """controller 판정 T8-b·T8-c(리뷰 Minor 3) — milestone_dates_error 가 내는
    네 이유(마감 없음·마감 형식·시작 형식·순서) 전부가 handle_milestone_add 를
    400 으로 떨어뜨린다. 라벨이 있어도 통과 못 한다 — 그 프로젝트에 마일스톤이
    생기지 않는다. 이유마다 새 프로젝트를 써 앞선 케이스의 400 이 다음 케이스의
    행 개수 단언을 흐리지 않게 한다."""
    c = tracker.connect()
    pid = tracker.project_create(c, "kbd2", "둘")
    c.close()
    fields = {"label": "형식"}
    if start:
        fields["start"] = start
    if due:
        fields["due"] = due
    code, _body, loc = projects.handle_milestone_add("kbd2", _f(**fields))
    assert code == 400 and loc == "", reason
    c = tracker.connect()
    try:
        n = c.execute("SELECT COUNT(*) FROM project_milestone WHERE project_id=?",
                      (pid,)).fetchone()[0]
    finally:
        c.close()
    assert n == 0, reason


def test_new_form_rejects_mid_from_another_project():
    """controller 판정 T8-c(리뷰 Minor 4) — B 프로젝트의 마일스톤 id 를 A 프로젝트
    key 로 보내면(새 입력칸 꼴) 거절(400)하고 B 의 날짜는 그대로다.
    `milestone_set_dates` 의 소유권 SELECT(`WHERE id=? AND project_id=?`)를
    `handle_milestone_date` 경유로 누른다(직접 tracker 단위 테스트가 아니라)."""
    _project()   # 프로젝트 "kbd"(A) — 존재만 필요, 그 마일스톤은 안 쓴다.
    c = tracker.connect()
    pid_b = tracker.project_create(c, "kbdb", "비")
    mid_b = tracker.milestone_add(c, pid_b, "B 일정", "2026-11-10", "2026-11-01")
    c.commit()
    c.close()
    code, _body, loc = projects.handle_milestone_date(
        "kbd", _f(mid=str(mid_b), start="2026-11-02", due="2026-11-12"))
    assert code == 400 and loc == ""
    assert _ms(mid_b) == {"start": "2026-11-01", "due": "2026-11-10"}


def test_project_page_has_date_fold_form():
    _project()
    with LiveConsole() as lc:
        code, html = lc.get("/projects/kbd")
    assert code == 200 and '<details class="msdate"><summary>날짜</summary>' in html
    assert 'name="start"' in html and 'name="due" required' in html
    assert 'name="back" value="/projects/kbd"' in html


# 일정 시각과 삭제(spec 3e)는 판 G 가 google 플러그인으로 옮겼다 — `plugins/google/tests/test_kbd_repairs_google.py`.


# ---- Esc 닫기(spec 3j) --------------------------------------------------------

def test_layerkeys_js_closes_drawer_then_quick_actions_and_yields():
    js = _js("layerkeys.js")
    assert "var ids=['mtog','fabtog'];" in js                # 덮는 서랍이 먼저(판정 T10-d), 한 번에 하나
    assert "defaultPrevented" in js and "details.rowmenu[open]" in js


def test_tray_js_close_and_focus_restore():
    js = _js("tray.js")
    assert "window._codeTray={add:trayAdd,close:trayClose}" in js
    assert "'Escape'" in js and "traytoggle" in js


# ---- j/k 목록(spec 3k) --------------------------------------------------------

def test_keys_js_walks_data_rows_and_focusable_rows():
    js = _js("kbdbase.js")   # 행 모집단은 늘 실리는 키 바탕으로 옮겼다(#2345 판단 28 — keys.js 는 window._kb0 로 받는다)
    assert "[data-rows] > *" in js and "tabindex" in js
    # 태스크 12 가 이 글자를 상수로 뺀다 — 그 전까지 모집단 선택자는 이 한 줄이다.
    # #1077 이 타일(.tilegrid 자식)과 data-nav-item 을 같은 모집단에 넣었다.
    assert "'.rows .row, a.row, .row.drow, [data-rows] > *, .tilegrid > *, [data-nav-item]'" in js
    # 접힌 details 안쪽은 이 크로뮴에서 offsetParent 가 null 이 아니다 — 접힌 곳의 행·링크는
    # checkVisibility 로 거른다(안 그러면 j 가 멈춘다). 동작은 흐름 7 이 잰다. 그 호출은 shown() 본문 안에서
    # 잰다(최종 리뷰 m4) — 파일 어디든 글자만 보면 shown() 위 주석으로도 채워진다.
    shown = js[js.index("function shown(el){"):]
    shown = shown[:shown.index("}") + 1]
    assert "el.checkVisibility()" in shown and "vis(el)" in shown


def _src(name):
    with open(os.path.join(HERE, name), encoding="utf-8") as f:
        return f.read()


def test_seven_lists_carry_markers():
    assert '<div data-rows style="display:contents">' in _src("notifications.py")
    # 판정 T11-c 의 통지 묶음은 이슈 #2308 판 3 에서 「모두」 한 목록으로 합쳤다 — 따로 선 목록이 없다.
    assert 'id="notices"' not in _src("notifications.py")
    # 머지 큐(이슈 #2413 판 1) — 절마다 목록 하나, 자식 하나하나가 행(`merge_rows_view`)
    assert '<div class="mq-list" data-rows>' in _src("merge_rows_view.py")
    # 배치는 절마다 타일 격자다(#1078 → 이슈 #2310) — 타일 자체가 항목이고(.tilegrid > *), 화면의 첫 타일만 Tab 이 닿는다
    assert '<div class="tilegrid">' in _src("batch.py") and "<div data-wd-tiles>" in _src("batch.py")
    assert '<div class="mq-item" id="{key}" tabindex="-1"' in _src("merge_rows_view.py")
    assert 'tabindex="{0 if first else -1}" data-key="job-' in _src("batch.py")
    # 비서 일정(판 G 가 google 플러그인으로 옮겼다) — 이슈 #2308 부터 공용 행 → 판 부품이라 행 자체가 항목(`data-nav-item`)이다
    assert "rowpanel.row(key=f'cal-" in _src(os.path.join("plugins", "google", "assist.py"))
    assert "data-nav-item" in _src("rowpanel.py")
    assert '<div class="card" data-rows>' in _src("inbox.py")
    plan_src = _src("plan.py")
    assert 'data-reorder="1" data-reorder-reload="1" data-rows' in plan_src
    # 판정 T11-a — /plan 은 간트의 행 세 무리를 화면 순서대로 걷는다.
    # 필터 칸(#20485)이 같은 무리를 거를 때 한 덩이로 숨기는 표지 `data-wd-fgroup` 이 붙었다 — data-rows 는 그대로다
    assert '<details class="gsec"{open_attr} data-wd-fgroup data-rows>' in plan_src
    assert '<div data-rows style="display:contents">' in plan_src


def test_milestone_rows_are_walkable():
    _project()
    with LiveConsole() as lc:
        code, html = lc.get("/projects/kbd")
    assert code == 200 and 'data-rows' in html
    assert '<div class="row" tabindex="-1"><div class="row-main">' in html


# 글자 재기만으로는 「자식 하나하나가 행」이라는 계약(`[data-rows] > *`)을 못 잰다 —
# 렌더된 HTML 에서 표식 원소의 직계 자식을 뽑아 그 모집단을 직접 본다.
_VOID = frozenset("area base br col embed hr img input link meta param source track wbr".split())


class _Marked(HTMLParser):
    """`data-rows` 를 가진 원소마다 (태그, 속성, 직계 자식 [(태그, 속성)…])를 문서 순서로 모은다."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []          # [태그, 자식 리스트 또는 None]
        self.found = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if self.stack and self.stack[-1][1] is not None:
            self.stack[-1][1].append((tag, a))
        if tag in _VOID:
            return
        kids = None
        if "data-rows" in a:
            kids = []
            self.found.append((tag, a, kids))
        self.stack.append([tag, kids])

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                return


def _marked(html):
    p = _Marked()
    p.feed(html)
    return p.found


def _classes(kids):
    return [(a.get("class") or "").split() for _t, a in kids]


def test_notifications_list_children_are_all_rows():
    import notifications
    import notify
    c = tracker.connect()
    for i in range(2):
        notify._store(c, "2026-09-29T09:00:0%d" % i, "other", "알림 %d" % i, "", "", 3, None, "", "")
    c.close()
    found = _marked(notifications.render_page("T"))
    assert len(found) == 1
    tag, attrs, kids = found[0]
    assert (tag, attrs.get("style")) == ("div", "display:contents")
    assert len(kids) == 2 and all("nrow" in cl for cl in _classes(kids))


def test_notifications_all_kinds_share_one_marked_list():
    """「모두」(결정 2308.1 답 3)는 요구와 통지를 한 목록에 싣는다 — 옛 접힌 통지 묶음(details#notices, 판정 T11-c)은
    걷혔고, j/k 는 한 `data-rows` 목록을 문서 순서대로 걷는다. 같은 행이 두 목록에 두 번 서지 않는다."""
    import notifications
    import notify
    c = tracker.connect()
    notify._store(c, "2026-09-29T09:00:00", "other", "요구", "", "", 3, None, "", "")
    for i in range(2):
        notify._store(c, "2026-09-29T09:01:0%d" % i, "merge", "통지 %d" % i, "", "", 3, None, "", "")
    c.close()
    html = notifications.render_page("T")
    found = _marked(html)
    assert [(t, a.get("style")) for t, a, _k in found] == [("div", "display:contents")]
    assert len(found[0][2]) == 3 and all("nrow" in cl for cl in _classes(found[0][2]))
    assert 'id="notices"' not in html


def test_merge_request_cards_are_walkable_and_empty_queue_is_not_wrapped():
    import merge_queue
    assert not _marked(merge_queue.render_page("T"))              # 빈 목록 — 안내 카드만 선다(스크립트 글의 선택자는 표지가 아니다)
    c = tracker.connect()
    iid = tracker.create(c, "이슈", size="M")
    tracker.merge_req_create(c, iid, "feature/a", "초록 증적")
    tracker.merge_req_create(c, iid, "feature/b", "초록 증적")
    c.close()
    found = _marked(merge_queue.render_page("T"))
    assert len(found) == 1
    _tag, attrs, kids = found[0]
    assert attrs.get("class") == "mq-list"                        # 이슈 #2413 판 1 — 같은 절(손댈 것)의 목록 하나
    assert len(kids) == 2
    assert all(a.get("tabindex") == "-1" and "mq-item" in a["class"].split() for _t, a in kids)


def test_batch_job_cards_are_walkable_and_the_new_job_card_is_outside():
    import batch
    c = tracker.connect()
    j1 = tracker.batch_job_create(c, "a", "cut-gate-effect", "가잡")
    tracker.batch_sched_add(c, j1, "3", "08:30")
    j2 = tracker.batch_job_create(c, "b", "issue-steward", "나잡")
    tracker.batch_sched_add(c, j2, "3", "08:35")
    c.close()
    html = batch.render_page("T", now="2026-08-20T08:00:00")
    # 타일 격자(#1078) — 격자의 자식 하나하나가 잡 타일이고, Tab 은 화면의 첫 타일에만 닿는다(나머지는 -1, 절이 여럿이어도)
    grid = html[html.index('<div data-wd-tiles>'):]
    grid = grid[:grid.index('<details class="card"><summary>새 잡 만들기')]   # 만들기 폼은 격자 밖이다
    tabs = re.findall(r'<article class="card bt[^"]*" tabindex="(-?\d)" data-key="job-\d+" data-job="\d+" data-title="[^"]+">', grid)
    assert len(tabs) >= 2 and tabs[0] == "0" and set(tabs[1:]) == {"-1"}, tabs
    assert grid.count("<article") == len(tabs)


# 비서 일정 행의 포커스(`test_assist_schedule_rows_take_row_focus_but_mail_rows_do_not_need_it`)는 google
# 플러그인 `tests/test_kbd_repairs_google.py` 로 옮겼다(판 G).


def test_inbox_children_card_is_walkable_and_logs_card_is_not():
    c = tracker.connect()
    parent = tracker.create(c, "부모 조각", kind="idea")
    kids_ids = [tracker.create(c, "자식 %d" % i, kind="idea", parent_id=parent) for i in range(2)]
    tracker.add_log(c, parent, "덧붙임")
    c.commit()
    c.close()
    with LiveConsole() as lc:
        code, html = lc.get("/inbox/%d" % parent)
    assert code == 200
    found = _marked(html)
    assert len(found) == 1
    _tag, attrs, kids = found[0]
    assert attrs.get("class") == "card" and len(kids) == 2
    assert all(cl == ["row"] for cl in _classes(kids))
    for kid_id in kids_ids:
        assert '<div class="row"><a href="/inbox/%d">' % kid_id in html


def test_plan_marks_the_three_row_groups_in_screen_order():
    c = tracker.connect()
    tracker.create(c, "큐 일", size="S")
    done = tracker.create(c, "끝난 일", size="S")
    tracker.update(c, done, state="done")
    hold = tracker.create(c, "보류 일", size="S")
    tracker.update(c, hold, state="hold")
    c.commit()
    c.close()
    with LiveConsole() as lc:
        code, html = lc.get("/plan?view=gantt")
    assert code == 200
    found = _marked(html)
    assert [(t, "data-reorder" in a, a.get("style"), "open" in a) for t, a, _k in found] == [
        ("details", False, None, True), ("div", True, None, False), ("div", False, "display:contents", False)]
    done_kids, queue_kids, off_kids = (k for _t, _a, k in found)
    assert [t for t, _a in done_kids] == ["summary", "div"] and _classes(done_kids)[1][0] == "row"
    assert len(queue_kids) == 1 and "data-rid" in queue_kids[0][1]
    assert len(off_kids) == 1 and _classes(off_kids)[0][0] == "row"
    # 접기·구획 띠는 모집단에서 빠진다 — 링크도 tabindex 도 없다
    assert "tabindex" not in done_kids[0][1] and done_kids[0][1].get("class") == "seclab"


# ---- /keys 설명(spec 5) -------------------------------------------------------

def test_keys_page_lists_the_new_keys():
    import keys_page
    text = " ".join(d for _k, d in keys_page.FIXED)
    # 「접기」 한 낱말은 기존 줄(「diff 열기·접기」·「선택 접기가 먼저」)에 이미 있어 새 줄이 빠져도
    # 초록이다(판정 T13-c) — 바늘은 새 줄에만 있는 글자다.
    # 「명령 팔레트」 → 「「동작」」: Ctrl+K 창은 #1409 로 검색 창의 「동작」이 됐고 키 표 하나(#2345 판단 18)가 시안 문구로 고쳤다.
    for needle in ("「동작」", "구획 안에서 한 칸", "행 메뉴 안에서", "문맥 펼치기", "접기(삼각형 표시) 열고 닫기"):
        assert needle in text, needle


def test_keys_page_new_lines_say_when_they_work():
    """판정 T13-a(spec D2) — Alt 키는 단축키를 켰을 때만 되고, 팔레트(Ctrl+K — #2345 판단 28 로 끔에서도 산다)와 나머지 셋
    (행 메뉴 키·검색 결과 Space·접기)은 꺼도 된다. 설정 화면 스스로 그 가름을 말해야 사용자가 끈 뒤 안 되는 키를 고장으로 안 읽는다."""
    import keys_page
    on_only, off_ok = "단축키를 켰을 때만", "단축키를 꺼도 된다"
    import keytable
    # 키 칸은 키 표가 쓰는 조립으로 만든다 — 렌더된 키 마크업을 글자로 박으면 그 모양이 바뀔 때 함께 깨진다(리뷰 Minor 4).
    # 키 표 하나(#2345 판단 18)에서는 같은 키 칸이 여러 줄(검색 창 접이의 Alt ↑ ↓ 등)이라 줄 고유의 글로 하나를 고른다.
    k = lambda *keys: keytable.key_html(keys)  # noqa: E731

    def line(key, needle=""):
        found = [d for kk, d in keys_page.FIXED if kk == key and needle in d]
        assert len(found) == 1, key
        return found[0]

    ctrl_k = line(k("Ctrl", "K"))
    alt = line(k("Alt", "↑", "↓"), "구획 안에서")
    assert off_ok in ctrl_k and on_only not in ctrl_k
    shift2 = line(k("Shift", "Shift"), "검색 창")
    assert off_ok in shift2 and on_only not in shift2
    # Alt 줄은 키만 켬일 때 되고, 같은 줄이 말하는 행 메뉴 옮기기 버튼은 꺼도 된다 — 둘 다 적혀야 한다.
    assert on_only in alt and "옮기기 버튼은 " + off_ok in alt
    # 행 메뉴 안 ↑/↓ 는 키 표에서 `.` 줄(행 메뉴)의 글로 모였다 · 검색 결과 Space 는 「코드 화면에서만」 접이 · 접기는 Space 줄
    menu_keys = (k("."), "행 메뉴 안에서")
    for key in (menu_keys, (k("Space"), "문맥 펼치기"), (k("Space"), "접기(삼각형 표시)")):
        d = line(*key)
        assert off_ok in d and on_only not in d, key
    # 행 메뉴 안 보관 기간 select 는 ↑/↓·Tab·Esc 를 제 것으로 쓴다(rowmenu.js 의 select 예외, spec 3j) — 「Esc 는 닫고 ⋯ 로,
    # Tab 은 닫고 다음으로」가 거기서는 사실이 아니라 예외를 그 두 말 바로 뒤에 적는다(리뷰 Minor 2).
    menu = line(*menu_keys)
    assert "보관 기간 칸은 예외" in menu
    assert menu.index("Tab 은 닫고 다음으로") < menu.index("보관 기간 칸은 예외")


def test_keys_page_header_admits_the_exceptions():
    """판정 T13-a — 표 머리와 부제가 「입력란 밖에서만 듣고 Ctrl·Alt 는 브라우저 몫」이라고만 하면 같은 화면
    아래의 새 줄(입력칸 안에서도 되는 Ctrl+K, Alt+↑/↓)과 부딪힌다. 예외를 한 구절로 적는다."""
    import keys_page
    html = keys_page.render_page("T")
    assert "입력란 밖에서 듣는다(Ctrl+K 는 안에서도)" in html                          # 부제
    assert "표에 적힌 것은 예외, Ctrl+K 는 입력란 안에서도 듣는다" in html               # 표 머리


def test_keys_page_switch_says_the_basics_stay_on():
    """리뷰 Minor 3(spec D2) — 「끄면 키 처리 스크립트 자체를 싣지 않는다」만 있으면 끈 사람에게 모든 키가 사라진다고 읽힌다.
    행 메뉴·접기 같은 기본 조작은 늘 켜져 있다는 구절이 스위치 설명 안에 선다."""
    import keys_page
    html = keys_page.render_page("T")
    phrase = "행 메뉴·접기 같은 기본 조작은 그대로"
    assert phrase in html
    sw = html.index('name="hk_enabled"')
    # 스위치 체크박스와 다음 카드(화면 이동) 사이 — 화면 어딘가에 같은 글자가 있다고 통과하지 않는다
    assert sw < html.index(phrase) < html.index("화면 이동 —", sw)
    # 판단 28·시안 글 — 끔에서도 사는 셋을 이름으로(셋이 정말 사는지는 tests/test_keys_layer_js.py 의 node 시험이 잰다)
    off3 = "Ctrl+K·Shift 두 번·행 메뉴의 화살표는 그대로다"
    assert sw < html.index(off3) < html.index("화면 이동 —", sw)


# ── 이슈 #1077(계획서 #1055 §3.4) — 공통 키 층·포커스 복원·숫자 키 가드. 동작은 tests/live/keyboard-only.mjs
#    흐름 13 이 잰다. 여기서는 그 동작이 기대는 표식과 경계만 문자열로 지킨다.

def _fn(js, name):
    body = js[js.index("function " + name + "("):]
    return body[:body.index("\n  }\n")]


def test_1077_number_keys_answer_only_visible_buttons():
    """숫자 답은 보이는 결정에만 — 행 안 접힌 단계 패널(/sessions)의 버튼이 첫 일치라도 안 누른다."""
    body = _fn(_js("keys.js"), "answerRow")
    assert "querySelectorAll(sel)" in body and "shown(bs[i])" in body
    assert "querySelector(sel)" not in body.replace("querySelectorAll(sel)", "")


def test_1077_arrows_yield_to_widgets_that_own_them():
    """방향키를 제 것으로 쓰는 부품(코드 블롭 커서, 코드 고르기 탭, 추적 팝업, 열린 dialog)이 있으면 손대지
    않는다 — 그 처리기들은 window·document 에 따로 걸려 순서상 keys.js 가 먼저 먹을 수 있다."""
    js = _js("keys.js")
    assert "var ARROW_OWN='.code > .l, .pktab, .tracepop, dialog[open]';" in js
    body = _fn(js, "arrow")
    assert "details.rowmenu[open]" in body and "ARROW_OWN" in body
    # 처리 못 하면 false — 기본 스크롤을 막지 않는다
    assert "if(arrow(e.key))e.preventDefault();" in js


def test_1077_escape_leaves_open_menu_to_rowmenu():
    """열린 행 메뉴의 Esc 는 rowmenu.js 몫이다 — keys.js 가 먼저 받으면 메뉴는 열린 채 포커스만 빠진다."""
    body = _fn(_js("keys.js"), "escape")
    assert body.index("details.rowmenu[open]") < body.index("input.edittog:checked")


def test_1077_focus_keep_contract():
    sk = _js("scroll_keep.js")
    assert "window._focusKeep={key:key,restore:restore,keyOf:keyOf,save:save,saveFor:saveFor};" in sk   # save — #1082 패널 폼, saveFor — #20252 판 4 대화 면 ←
    assert "el.closest(ITEM)" in sk and "var FK='esq:fk'" in sk
    # 열쇠는 목록 항목만 — 로드맵 막대의 data-key(같은 값 여럿)를 항목으로 치지 않는다(리뷰 Minor)
    assert "ITEM='.row[data-key], .sl-item[data-key]" in sk
    # 항목 안 자리(행 자체·행 버튼·링크)까지 적어 같은 요소로 돌아간다(리뷰 I4a)
    assert "el.matches('[role=button]')" in sk
    # 같은 경로로 돌아왔을 때만, 화면이 스스로 준 포커스(#new 제목 칸)는 이긴다
    assert "v.p===here()" in sk and "a!==document.body" in sk
    assert "window._focusKeep.key(el)" in _js("frag.js")
    sj = _js("sessions.js")
    assert "window._focusKeep.key(root)" in sj
    # 열쇠는 행을 옮기기 전에 잰다(리뷰 I4b) — 펼친 패널을 옮기면 그 안 포커스가 body 로 떨어진다
    assert sj.index("window._focusKeep.key(root)") < sj.index("newEx.replaceWith(oldEx)")
    assert "data-key=\"issue-{r[\"id\"]}\"" in _src("issues.py")


def test_1077_self_focus_items_and_tilegrid():
    js = _js("keys.js")
    base = _js("kbdbase.js")   # 모집단·focusRow 는 늘 실리는 키 바탕으로 옮겼다(#2345 판단 28)
    assert "var SELF='.tilegrid > *, [data-nav-item]';" in base
    assert "r.matches(SELF)" in _fn(base, "rowEntry")
    assert "setAttribute('tabindex','-1')" in _fn(base, "focusRow")
    assert "[data-nav-main]" in _fn(js, "enter")


def test_1077_review_fixes_keys():
    js = _js("keys.js")
    # 길게 누른 방향키는 반복도 걷는다(리뷰 I3)
    assert "if(!/^Arrow(Up|Down|Left|Right)$/.test(e.key))return;" in js
    assert "e.defaultPrevented||e.repeat||" not in js
    # 코드 화면에서 [ ] 로 화면을 떠나지 않는다(리뷰 I2)
    assert "document.querySelector('.code > .l'))return;" in _fn(js, "subtab")
    # 본문 포커스의 ↓ 는 화면 안 항목만 잡는다(리뷰 I5)
    # (#1179 이 ← → 보기 전환을 끼우며 판정을 inView 로 묶었다 — 뜻은 그대로: 화면 밖 첫 행이면 ↓ 를 흘린다)
    assert "rs[f].row.getBoundingClientRect().top<window.innerHeight" in _fn(js, "arrow")
    assert "if(!inView)return false;" in _fn(js, "arrow")


def test_tile_keys_follow_screen_geometry_and_main_action_only():
    """#1078 리뷰 — 격자 안 ↑↓ 는 화면 좌표로 고른다(펼친 타일·dense 채움에서 문서 순서 ± 열 수가 어긋난다),
    타일의 Enter 는 data-nav-main 만 누른다(계정 타일의 첫 링크는 「전환」 hard op 확인이다), 타일 안 행은
    항목이 아니다. 동작은 사본 콘솔 Playwright 가 잰다 — 여기는 그 갈래가 지워지지 않았는지만 본다."""
    js = _src(os.path.join("web", "keys.js"))
    arrow = js[js.index("function arrow(k){"):js.index("function enter(){")]
    assert "getBoundingClientRect()" in arrow and "gridTemplateColumns" not in arrow
    enter = js[js.index("function enter(){"):js.index("function spaceTarget(){")]
    assert "a.matches('.tilegrid > *')?null:linkOf(a)" in enter
    base = _src(os.path.join("web", "kbdbase.js"))   # rowEntry 는 늘 실리는 키 바탕으로 옮겼다(#2345 판단 28)
    entry = base[base.index("function rowEntry(r){"):base.index("function rows(){")]
    assert "r.parentElement.closest('.tilegrid > *')" in entry


# ---- 늘 실리는 키 바탕(#2345 판단 26·27·28) ----------------------------------


def test_kbdbase_escape_yields():
    js = _js("kbdbase.js")
    esc = js[js.index("function onEsc("):]
    assert "e.defaultPrevented" in esc and "isComposing" in esc
    assert "dialog, .sw-layer, .sw-sheet, [data-swpage]" in js
    # 거르기 칸의 Esc 는 공용 모듈(web/filterbox.js — 한 번 지움·두 번 칸 나감, 이슈 #20007 판 3 판단 28) 몫이다. 키 바탕은
    # 「값 둔 채 첫 행으로」 갈래를 지웠다 — 모듈이 칸 자리에서 먼저 막고(defaultPrevented) 여기는 비킨다
    on_esc = js[js.index("function onEsc("):js.index("function onFilterKey(")]
    assert "data-wd-filter" not in on_esc and "firstRow" not in on_esc
    assert "e.preventDefault();" in _js("filterbox.js") and "inp.blur()" in _js("filterbox.js")


def test_kbdbase_back_falls_back_to_sel():
    body = _js("kbdbase.js"); b = body[body.index("function back("):]
    assert b.index("document.contains") < b.index(".sel") < b.index("blur()")
    assert "preventScroll:true" in b
