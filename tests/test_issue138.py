"""순서 끌기 저장(`/issues/reorder`, `web/reorder.js`)의 계약 — 일정 화면이 쓴다.

구획 간 끌기(이슈 #138)는 상태별 목록과 함께 걷혔다(이슈 #20619). 남은 것은 순서 저장, 걷힌 쓰기 칸의 거절,
순서 끌기 JS 의 포인터 함정 그물이다.
"""
import issues
import oldissues
import tracker
import ui


def _conn():
    return tracker.connect()


def _state(iid):
    conn = _conn()
    try:
        return tracker.get(conn, iid)["state"]
    finally:
        conn.close()


def _ranks():
    conn = _conn()
    try:
        return {r["id"]: r["rank"]
                for r in conn.execute("SELECT id,rank FROM issue")}
    finally:
        conn.close()


# ── 서버 계약: 순서 저장 ────────────────────────────────────────────────

def test_plain_reorder_unchanged():
    """`to` 없는 제출은 옛 계약 그대로 — /plan 순서 드래그가 여기 얹혀 산다."""
    issues.handle_create({"title": ["a"], "back": ["/"]})
    issues.handle_create({"title": ["b"], "back": ["/"]})
    assert issues.handle_reorder({"ids": ["2,1"]}) == (200, "ok", "")
    assert _ranks() == {1: 2, 2: 1}
    assert (_state(1), _state(2)) == ("open", "open")


def test_the_old_list_write_keys_are_rejected_before_anything_runs():
    """켜 둔 옛 상태별 탭의 끌기(`to`·`sid`·`confirm`·`pin`)는 400 이고 순서도 상태도 안 바뀐다(이슈 #20619)."""
    issues.handle_create({"title": ["a"], "back": ["/"]})
    issues.handle_create({"title": ["b"], "back": ["/"]})
    before = _ranks()
    for extra in ({"to": ["done"], "sid": ["1"]}, {"to": ["doing"]}, {"sid": ["1"]}, {"confirm": ["1"]}, {"pin": ["1"]}):
        form = {"ids": ["2,1"], **extra}
        assert issues.handle_reorder(form) == (400, oldissues.WRITE_GONE, ""), form
    assert _ranks() == before
    assert (_state(1), _state(2)) == ("open", "open")


# ── JS 계약(화면에 실제로 실리는 문자열) ────────────────────────────────

def test_reorder_js_autoscrolls_and_replaces_while_scrolling():
    """목록 끝은 폰 한 화면에 안 들어온다. 손가락이 멈춰
    있으면 pointermove 가 안 오므로 스크롤 틱마다 자리를 다시 잡아야 한다."""
    js = ui.REORDER_JS
    assert "window.scrollBy(0,sc.d);place(lastY);" in js
    # 드롭·취소 어느 쪽으로 끝나도 타이머가 살아 있으면 화면이 계속 흐른다.
    # **정의부를 빼고 호출 지점을 문 단위로 센다** — `js.count("stopScroll()")`
    # 는 `function stopScroll(){` 을 함께 세어 그물 여유가 0이 된다.
    assert "if(!d){stopScroll();return}" in js        # 가장자리를 벗어남
    assert "if(!drag){stopScroll();return}" in js     # 틱 안 fail-closed
    assert "    stopScroll();\n" in js               # drop


def test_reorder_js_keeps_the_old_pointer_traps():
    """옛 함정 셋(capture 는 안정 노드에·종료는 window 에도·pointerId 대조)은
    그대로 유효해야 한다.

    **`pointercancel` 이 `drop` 이던 자리는 이슈 #149 가 갈랐다** — 낡은 단언을
    그대로 두면 수리가 빨갛게 뜨고, 그 빨강은 "빨간 걸 무시하는 법"을 가르친다.
    소유권은 아래 `test_reorder_cancel_does_not_save` 로 옮겼다."""
    js = ui.REORDER_JS
    assert "list.setPointerCapture(pid)" in js
    assert "window.addEventListener('pointerup',drop)" in js
    assert "window.addEventListener('pointercancel',cancel)" in js
    assert js.count("e.pointerId!==pid") >= 2


def test_reorder_js_redraws_when_the_dom_moved_but_nothing_was_sent():
    """리뷰 I4 — rank 컨테이너 순서가 안 바뀌는 드래그는 서버로 아무것도 안 간다. 그런데 DOM 은 이미 움직였다: 그대로
    두면 화면은 새 순서, DB 는 옛 순서인데 알림도 새로고침도 없다."""
    js = ui.REORDER_JS
    assert "beforeprev=drag.previousElementSibling;" in js
    assert "if(el.previousElementSibling!==beforeprev)location.reload();" in js


def test_reorder_js_stops_the_scroll_timer_from_inside_the_tick():
    """drop 이 안 불린 채 상태가 풀리는 경로에서도 타이머가 죽어야 한다."""
    assert "if(!drag){stopScroll();return}" in ui.REORDER_JS


def test_reorder_js_guards_secondary_pointers():
    """자동 스크롤이 붙은 뒤로 우클릭 드래그는 화면이 흐르는 사고가 된다."""
    assert "if(drag||e.button||e.isPrimary===false)return;" in ui.REORDER_JS


def test_drag_affordance_does_not_shift_the_layout():
    """드래그 시작 순간 소제목 여백을 바꾸면 방금 잡은 행이 손가락 밖으로
    튄다(소제목 3개 × 약 10px). 배경·테두리만 바꾼다."""
    css = ui.CSS if hasattr(ui, "CSS") else ui.page("t", "")
    assert ".rows.dnd .sect{padding" not in css


def test_plan_screen_has_no_buckets_so_it_can_never_send_a_transition():
    """/plan 은 같은 JS·같은 엔드포인트를 쓴다 — 거기에 `.sect` 나 완료 드롭
    카드가 하나라도 생기면 순서 드래그가 조용히 상태 전이를 쏘기 시작한다.
    회귀가 아니라 **앞으로 생길 회귀**를 막는 가드다."""
    import plan
    conn = _conn()
    a = tracker.create(conn, "열린일", size="M")
    tracker.update(conn, a, state="doing")
    tracker.create(conn, "또 열린일", size="M")
    conn.close()
    html = plan.render_page("tok")
    assert 'data-reorder="1"' in html           # 순서 드래그는 살아 있고
    assert 'class="sect"' not in html           # 구획 소제목은 없고
    assert '<div class="card iss-done" data-drop="done"' not in html
