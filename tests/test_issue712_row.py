"""#712 태스크 C — 저장 뒤에도 보던 자리가 남는다.

같은 판의 목록 행 위계(태그 토큰·알약·판정 세그먼트) 시험은 상태별 목록과 함께 걷었다(이슈 #20619).
"""


def test_saving_keeps_the_scroll_position(conn):
    """이 콘솔의 폼은 전부 POST → 302 → 새 GET 이라 브라우저가 스크롤을 0 으로
    놓는다 — 143행짜리 목록에서 판정 한 번, 메뉴 항목 한 번마다 보던 자리를
    잃으면 「훑으며 처리한다」가 성립하지 않는다(사용자 피드백 2026-09-21).

    좌표를 되돌린다. 앵커(`#i123`)가 아닌 이유는 둘이다 — 앵커는 그 행을
    화면 맨 위로 올려 붙여 앞뒤 맥락이 날아가고, 저장 뒤 **사라지는** 행
    (보관·판정 확정)에는 붙일 앵커 자체가 없다."""
    import ui
    assert ui.SCROLL_KEEP_JS in ui.SHELL_JS_PARTS
    js = ui.SCROLL_KEEP_JS
    # 제출 때 담고, 같은 경로로 돌아왔을 때만 되돌린다 — 상세로 튕기는
    # 동작(고정 등)이 쓰고 간 값으로 엉뚱한 화면을 내리면 안 된다.
    assert "addEventListener('submit'" in js
    assert "v.p===here()" in js
    # **읽는 즉시 지운다** — 안 지우면 사람이 손으로 맨 위로 올린 뒤
    # 새로고침했을 때 화면이 제멋대로 도로 내려간다.
    assert js.count("removeItem(K)") == 2
    # 해시로 들어온 이동은 건드리지 않는다.
    assert "location.hash" in js
