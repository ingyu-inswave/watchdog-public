"""이슈 #20254 — 폰 길게 누르기 시트가 브라우저 링크 메뉴보다 먼저 열려도 그 메뉴를 막는다.

Chrome 은 제 길게 누르기 문턱에서 손가락 자리를 다시 짚어 contextmenu 를 내는데, 그때 그 자리는 이미 시트가 덮어 사건이
행이 아니라 시트 안으로 간다. 행 판정(`findDet`)만으로 막으면 그 경합에서 메뉴가 뜬다 — 시트를 연 손가락이 아직 눌려 있으면
(`tp.long && !tp.up`) 어디서 난 사건이든 막아야 한다. 실제 동작은 라이브 재현(리포트)이 재고, 여기서는 조건이 빠지지 않게만 잡는다.
"""
import re

import ui


def _handler():
    m = re.search(r"document\.addEventListener\('contextmenu',function\(e\)\{(.*?)\}\);", ui.SWIPE_JS)
    assert m, "swipe.js 의 문서 contextmenu 막이가 없다"
    return m.group(1)


def test_held_sheet_finger_blocks_menu_anywhere():
    h = _handler()
    assert "tp.long&&!tp.up" in h
    assert "findDet(e.target)" in h        # 시트 전(행 위) 막이도 그대로


def test_menu_block_stays_phone_only():
    assert _handler().startswith("if(phone()&&tp&&")   # 데스크톱 우클릭은 그대로

