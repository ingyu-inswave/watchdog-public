"""버튼 툴팁(이슈 #68 6항) — hover·롱프레스 두 경로와 오작동 방지."""
import json
import re
import shutil
import subprocess

import pytest

import issues
import projects
import tracker
import ui
from helpers import css_rule as _rule, inline_assets


# ── 부품 ────────────────────────────────────────────────────────────────

def test_tip_emits_both_data_and_title():
    """data-tip 은 우리 CSS 가 그리고, title 은 브라우저·스크린리더 폴백이다.
    한쪽만 내면 hover 툴팁이 두 겹으로 뜨거나(둘 다 CSS+title) 접근성이 빈다."""
    out = ui.tip("세션을 띄운다")
    assert 'data-tip="세션을 띄운다"' in out
    assert 'title="세션을 띄운다"' in out
    assert out.startswith(" ")          # 속성 앞 공백 — 태그에 그대로 이어 붙는다


def test_tip_escapes_quotes_and_tags():
    out = ui.tip('<b>"x"</b>')
    assert "<b>" not in out and '"x"' not in out
    assert "&lt;b&gt;" in out


def test_tip_empty_is_nothing():
    """설명이 없으면 빈 툴팁 상자가 뜨지 않아야 한다."""
    assert ui.tip("") == "" and ui.tip(None) == ""


# ── CSS·JS 계약 ─────────────────────────────────────────────────────────

def test_tip_bubble_is_hidden_until_asked():
    """기본은 숨김이다 — 안 그러면 모든 버튼 위에 상자가 상시로 떠 있다."""
    bubble = _rule(ui.CSS, "[data-tip]::after")
    assert "content:attr(data-tip)" in bubble
    assert "opacity:0" in bubble
    assert "pointer-events:none" in bubble      # 상자가 버튼 탭을 가로채면 안 된다


def test_tip_shows_on_hover_only_where_hover_exists():
    """폰(hover 없음)에서 :hover 는 탭 뒤에 눌어붙는다 — 미디어 쿼리로 가른다."""
    css = ui.CSS
    i = css.index("@media (hover:hover)")
    block = css[i:css.index("\n}", i)]
    assert "[data-tip]:hover::after" in block


def test_tip_long_press_class_opens_bubble():
    assert "opacity:1" in _rule(ui.CSS, "[data-tip].tipon::after")


def test_long_press_suppresses_the_click_that_follows():
    """롱프레스로 설명을 본 손가락이 떼어질 때 버튼이 실행되면 안 된다 —
    삭제·종료 버튼에서 이건 사고다. capture 단계에서 한 번 삼킨다."""
    js = ui.TIP_JS
    assert "preventDefault" in js and "stopPropagation" in js
    assert re.search(r"addEventListener\(\s*['\"]click['\"].*?true\s*\)", js, re.S)


def test_tip_js_is_shipped_on_every_page():
    assert ui.TIP_JS in inline_assets(ui.page("t", "<p>x</p>"))


def test_tip_bubble_shifts_by_edge_offset():
    """가장자리 밀어 넣기(#799) — 상자는 가운데 정렬에 --tipdx 만큼 더 옮긴다.
    변수가 없으면 0 이라 JS 가 없어도 종전 자리(가운데)다."""
    bubble = _rule(ui.CSS, "[data-tip]::after")
    assert "translateX(calc(-50% + var(--tipdx,0px)))" in bubble
    # 재는 동안은 펼치되 안 보인다 — 깜빡이면 호버마다 상자가 한 번 번쩍인다
    measure = _rule(ui.CSS, "[data-tip].tipmeasure::after")
    assert "display:block" in measure and "visibility:hidden" in measure


def test_tip_js_places_before_every_way_of_showing():
    """호버·포커스·롱프레스 세 길 모두 띄우기 직전에 place() 를 거친다 — 한 길만
    빠지면 그 길에서만 상자가 화면 밖으로 잘린다(#799: 호버도 포커스도 잘렸다)."""
    js = ui.TIP_JS
    assert "function place(el)" in js
    assert "'--tipdx'" in js
    assert re.search(r"addEventListener\('mouseover'[\s\S]*?place\(el\)", js)
    assert re.search(r"addEventListener\('focusin'[\s\S]*?forEach\(place\)", js)
    assert "place(el);el.classList.add('tipon')" in js   # 롱프레스: 자리 먼저, 띄우기는 뒤


def test_tip_js_bounds_include_clipping_ancestors():
    """뷰포트만 재면 가로 스크롤 상자 안의 툴팁이 그 상자에 잘린다(#799 독립 확인:
    /plan 순서 버튼이 .gwrap 에 21px 잘렸다). overflow-x 가 visible 이 아닌 조상의
    안쪽 폭으로 경계를 좁혀야 한다."""
    js = ui.TIP_JS
    assert "overflowX==='visible'" in js
    assert "var b=bounds(el)" in js


def test_tip_js_parses(tmp_path):
    """문법 오류 하나로 페이지의 모든 스크립트가 죽는다(한 <script> 안)."""
    import shutil
    import subprocess
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — 문법 검사를 건너뛴다")
    f = tmp_path / "tip.js"
    f.write_text(ui.TIP_JS)
    p = subprocess.run([node, "--check", str(f)], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr


# ── 실제 버튼 적용 ───────────────────────────────────────────────────────

def _detail(iid):
    return issues.render_issue_detail("tok", iid)[1]


def test_issue_detail_buttons_carry_tips():
    conn = tracker.connect()
    iid = tracker.create(conn, "제목", size="M")
    conn.close()
    html = _detail(iid)
    assert 'class="card bodycard"' in html      # 정말 이슈 상세인가
    n = html.count("data-tip=")
    assert n >= 4, f"툴팁 붙은 버튼 {n}개 — 주요 버튼에 설명이 없다"
    # 되돌릴 수 없는 버튼일수록 설명이 필요하다
    assert re.search(r'data-tip="[^"]*"[^>]*>\s*(<[^>]+>)?\s*삭제', html) or \
        re.search(r'삭제[^<]*</button>', html)


def test_project_detail_buttons_carry_tips():
    conn = tracker.connect()
    tracker.project_create(conn, "p1", "프로젝트")
    conn.close()
    html = projects.render_project_detail("tok", "p1")
    assert "브리프" in html                      # 정말 프로젝트 상세인가
    assert html.count("data-tip=") >= 2


def test_key_box_takes_the_browser_title_away_and_gives_it_back(tmp_path):
    """이슈 #20485 1-1 — 글쇠 상자가 선 동안 그 요소의 `title` 을 떼 브라우저 풍선이 겹치지 않게 하고, 상자를 거두면 되돌린다. `data-tip`
    없이 `title` 에만 글이 있는 요소(레일 접기 손잡이)는 그 글을 상자에 싣는다. 그새 화면이 새 `title` 을 달았으면 그것을 둔다."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — tip.js 검사를 건너뛴다")
    js = tmp_path / "t.js"
    js.write_text("""
var H = {}, boxes = [], noop = function(){};
function mk(at){ var a = at || {}; return {nodeType: 1, attrs: a, style: {}, hidden: false, offsetWidth: 80, offsetHeight: 20, innerHTML: '', clientLeft: 0, clientWidth: 900,
  classList: {add: noop, remove: noop, contains: function(){ return false; }},
  getAttribute: function(n){ return n in a ? a[n] : null; }, hasAttribute: function(n){ return n in a; },
  setAttribute: function(n, v){ a[n] = v; }, removeAttribute: function(n){ delete a[n]; },
  closest: function(){ return null; }, matches: function(){ return false; }, contains: function(){ return false; },
  getBoundingClientRect: function(){ return {left: 100, top: 100, right: 180, bottom: 130, width: 80, height: 30}; }}; }
var body = mk(); body.appendChild = noop;
var document = {body: body, documentElement: mk(), activeElement: body,
  createElement: function(){ var b = mk(); boxes.push(b); return b; },
  addEventListener: function(t, f){ (H[t] = H[t] || []).push(f); }, getElementById: function(){ return null; }, querySelectorAll: function(){ return []; }};
var window = {addEventListener: noop, innerHeight: 800, _keyActs: {keyFor: function(el){ return el.attrs.k ? {key: el.attrs.k, note: ''} : null; },
  keyName: function(el){ return el.attrs['data-tip'] || el.attrs['aria-label'] || ''; }}};
function getComputedStyle(){ return {overflowX: 'visible'}; }
%s
function over(t){ H.mouseover.forEach(function(f){ f({target: t, relatedTarget: null}); }); }
var chip = mk({k: '1', 'data-tip': '만든 순', title: '만든 순'}), fold = mk({k: 'b', title: '메뉴 접기 (기억)', 'aria-label': '메뉴 접기'}), far = mk();
var r = [];
over(chip); r.push('title' in chip.attrs, boxes[0].innerHTML.indexOf('만든 순') >= 0);
over(fold); r.push(chip.attrs.title, 'title' in fold.attrs, boxes[0].innerHTML.indexOf('메뉴 접기 (기억)') >= 0);
over(far); r.push(fold.attrs.title, boxes[0].hidden);
over(chip); chip.attrs.title = '새 글'; over(far); r.push(chip.attrs.title);
console.log(JSON.stringify(r));
""" % ui.TIP_JS, encoding="utf-8")
    p = subprocess.run([node, str(js)], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [False, True, "만든 순", False, True, "메뉴 접기 (기억)", True, "새 글"]
