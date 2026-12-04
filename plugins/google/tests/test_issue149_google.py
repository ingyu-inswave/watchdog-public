"""취소는 저장이 아니다(이슈 #149) — 달력 하네스 몫(판 G #1022).

옛 `tests/test_issue149.py::BLOCKS` 의 `ui.CALDRAG_JS` 칸을 옮겼다. 하네스는 google 플러그인의 전 화면
스크립트(`web/caldrag.js`)라 핵심 그물이 이름으로 부를 수 없다. 단언과 도우미(`_body`·`_reachable`·
`WRITES`)는 핵심 파일 그대로다.

달력 하네스는 capture 를 안정 노드(grid)에 걸고, lostpointercapture 는 아예 안 쓴다(계약: 취소 경로는
pointercancel·contextmenu·blur·Escape 넷뿐 — 다섯째를 만들지 않는다). **자리를 옮기지 않는 하네스는
되돌릴 자리가 없다** — 블록을 옮기지 않고 `.dragging` 클래스로 흐리게만 표시하므로, 복원은 위치가
아니라 그 클래스를 벗기는 것이다."""
import os

import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import test_issue149 as core  # noqa: E402

with open(os.path.join(ghelpers.PLUGIN_DIR, "web", "caldrag.js"), encoding="utf-8") as _f:
    JS = _f.read()
NAME = "google web/caldrag.js"


def test_pointercancel_goes_to_cancel_not_drop():
    assert "window.addEventListener('pointercancel',cancel)" in JS
    assert "window.addEventListener('pointercancel',drop)" not in JS
    # 정상 종료는 그대로 저장 경로다 — 취소를 갈랐다고 저장이 죽으면 고친 게 아니라 기능을 없앤 것이다.
    assert "window.addEventListener('pointerup',drop)" in JS


def test_cancel_path_never_writes():
    reach = core._reachable(JS, core._body(JS, "function cancel(e)"))
    for w in core.WRITES:
        assert w not in reach, f"{NAME}: 취소 경로가 {w} 에 닿는다"


def test_cancel_restores_the_screen():
    """끌던 자리에 그대로 두면 화면은 새 값, DB 는 옛 값인데 알림이 없다 — 이 하네스는 `.dragging` 을
    벗기는 것으로 되돌린다."""
    reach = core._reachable(JS, core._body(JS, "function cancel(e)"))
    assert "classList.remove('dragging')" in reach


def test_cancel_clears_the_drag_state():
    """상태를 안 비우면 그 페이지에서 드래그가 통째로 막힌다(#141 이 지불)."""
    body = core._body(JS, "function cancel(e)")
    reach = core._reachable(JS, body)
    assert "pointerId!==" in body              # 남의 포인터는 안 받는다
    assert "g=null" in reach or "drag=null" in reach


def test_capture_on_grid_and_no_lostpointercapture():
    """캡처를 실제로 잡고, lostpointercapture 를 안 쓴다는 것은 **확인 가능한 주장**이어야 한다 — 나중에
    필터 없는 리스너가 몰래 붙으면 빨갛게 선다(핵심 `TestLostPointerCaptureIsFiltered` 의 `flt=None` 갈래)."""
    assert "grid.setPointerCapture" in JS
    assert "lostpointercapture" not in JS, f"{NAME}: lostpointercapture 를 추가했으면 필터를 잰다"
