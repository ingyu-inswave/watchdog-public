"""이슈 #1179(#1139 판 B) — 키보드로 화면 안 걷기의 글자 계약.

실제로 먹는지(← → 로 주소가 바뀌는지, ↓ 한 번에 둘째 행 패널, b·z 토글)는 `tests/live/walk-keys.mjs` 가 누른다.
여기서는 그 하네스가 없을 때도 깨지면 안 되는 자리를 잰다 — 보기 칩 줄 여섯이 `data-tabs` 를 달았는지, 필터 칩은
안 달았는지, 키 목록 세 곳(keys.js switch · /keys 고정 표 · ? 겹침)이 같은 키를 말하는지."""

import ui


def _fn(js, name):
    i = js.index(f"function {name}(")
    j = js.index("\n  function ", i + 1)
    return js[i:j]


def test_view_chip_rows_carry_data_tabs():
    import flow_view
    import livediff
    import plan
    import search

    # 이슈 화면은 보기 칩 줄을 걷고 제목 줄 탭이 그 일을 한다(이슈 #20619) — ← → 는 keys.js 가 `nav.wf-tabs` 를 직접 고른다
    assert 'class="wf-tabs"' in flow_view.tabs_html({}, "work") and "data-tabs" not in flow_view.toolbar("turn").split("<script", 1)[0]
    import plugin_registry

    assert "data-tabs" in plan.view_bar("gantt", [plugin_registry.View("t", "week", "주", lambda *a, **k: "")])
    assert "data-tabs" not in plan.view_bar("gantt", [])      # 보기가 없으면 나눔 자체가 없다
    assert "data-tabs" in search._tabs("x", "issues")
    assert "data-tabs" in livediff._view_chips("s", livediff.VIEWS[0][0])
    # 여섯째였던 EdgeSquare `/db` 는 이슈 #2190 에서 탭을 걷고 한 화면 두 칸이 되어 data-tabs 를 달지 않았고, 이슈 #20190 이
    # 그 화면을 걷었다. 프로젝트 플러그인 화면은 관제소 레인이 켜지 않아 여기서 import 하면 게이트에서 깨진다(머지 큐 921).


def test_subnav_is_not_a_view_tab_row(monkeypatch):
    """상단 하위 탭은 [ ] 몫이다 — data-tabs 를 달면 본문 ← → 가 화면 묶음을 건너뛴다."""
    monkeypatch.setitem(ui.SUBNAV, "__t", (("/a", "A", ""), ("/b", "B", "")))
    monkeypatch.setitem(ui.GROUP, "/a", "__t")
    assert 'href="/b"' in ui.subnav("/a") and "data-tabs" not in ui.subnav("/a")


def test_arrow_goes_to_view_tab_from_body_and_plain_rows():
    js = ui.KEYS_JS
    vt = _fn(js, "viewTab")
    assert "querySelectorAll('[data-tabs], nav.wf-tabs')" in vt
    assert "if(!n)return false;" in vt                         # 끝에서 감지 않는다 — 키도 먹지 않는다
    assert "if(inHScroll())return false;" in vt                # 가로 스크롤 상자 안은 브라우저 몫(리뷰 I1)
    ar = _fn(js, "arrow")
    assert "if(!rs.length)return body&&side&&viewTab(k);" in ar
    assert "if(!g)return false;" in ar                           # 목록 행 포커스는 종전대로(본문 포커스만)
    assert "if(paneOf(it))return relKey(rs,i,k)||across(rs,i,k);" in ar   # 2단은 지금처럼 목록↔상세(펼침 할 일이 먼저, #20284)
    # 칩 포커스 분기가 viewTab 보다 앞 — 칩에 포커스가 있으면 포커스만 옮긴다
    assert ar.index("var tab=a&&a.closest&&a.closest('.chips .chip');") < ar.index("viewTab(k)")


def test_down_starts_from_selected_row():
    js = ui.KEYS_JS
    assert "rs[i].row.classList.contains('sel')" in _fn(js, "selIdx")
    assert "if(!held){i=selIdx(rs);" in _fn(js, "move")
    assert "if(!side&&selIdx(rs)>=0){move(k==='ArrowDown'?1:-1);return true;}" in _fn(js, "arrow")


def test_b_and_z_keys():
    js = ui.KEYS_JS
    # b 는 처리했을 때만 막는다 — 코드 화면에서 먼저 막으면 annot.js 가 defaultPrevented 로 줄 blame 을 버린다
    assert "case 'b':if(navFold())e.preventDefault();break;" in js
    nf = _fn(js, "navFold")
    assert "if(document.querySelector('.code > .l'))return false;" in nf
    assert "window._navfold.toggle();return true;" in nf
    assert "case 'z':e.preventDefault();zen(!zenOn());break;" in js
    z = _fn(js, "zen")
    assert "h.classList.add('zen','navfold');" in z
    assert "localStorage.getItem('wd.navfold')==='1'" in z      # 풀 때 저장된 접힘으로 되돌린다
    assert "setItem" not in z                                   # 집중 보기는 저장하지 않는다
    assert "if(zenOn()){zen(false);return true;}" in _fn(js, "escape")
    assert "window._navfold={toggle:toggle,label:label};" in ui.NAVFOLD_JS


def test_zen_css():
    css = ui.CSS
    assert "html.zen body > .top,html.zen body > .top + .chips{display:none}" in css
    desk = css.index("@media (min-width:1180px)")
    assert css.index("html.zen body{--colcap:none}") > css.index("html.navfold{--rail:56px}") > desk
    assert "html.zen body{max-width:none" not in css           # 768~1179 FAB 자리(리뷰 I2)


def test_zen_is_a_state_class_for_marking():
    """mark.js 는 화면 JS 가 붙였다 떼는 클래스를 선택자에서 뺀다 — html.zen 도 그렇다."""
    assert "|navfold|zen|" in ui.MARK_JS


def test_key_lists_agree():
    """keys.js switch · 키 표(#2345 판단 18 — /keys 고정 표와 ? 겹침이 함께 읽는 정본) — 새 키가 표에 한 줄씩 있고,
    겹침이 따로 적던 손 목록(helpRows)은 없다."""
    import keys_page
    import keytable
    js = ui.KEYS_JS
    assert "helpRows" not in js
    assert "case 'b':" in js and "case 'z':" in js
    for keys, word in ((("b",), "메뉴 접기·펴기"), (("z",), "집중 보기")):
        rs = [r for r in keytable.ROWS if r.keys == keys]
        assert len(rs) == 1 and word in rs[0].d, keys
    assert len([r for r in keytable.ROWS if "보기 전환" in r.d]) == 1
    assert keys_page.FIXED == keytable.fixed_rows()