"""대화 면 머리 「대화 목록」 단추와 펼침 판(이슈 #2348 판 1, 판단 78) — 계약 문자열.

단추(`button.tk-tl`)는 머리 아이콘 줄의 `nav.faces` 뒤·`.tk-views` 앞에 서고 탭 줄과 떨어져 있다. 펼침 판 틀(`role="dialog"`)은
대화 목록 부품(`talklist.panel`)을 그대로 담는다 — 거르기 칸·목록 칸은 `/sessions/talk` 조각과 `window.WDTalk` 가 맡는다.
"""
import re

import pytest

import talklist
import talkview
import tracker
import ui


@pytest.fixture
def page(monkeypatch):
    import commits
    monkeypatch.setattr(commits, "discover", lambda i: ([], ""))
    conn = tracker.connect()
    iid = tracker.create(conn, "대화 목록 시험 이슈", size="S")
    conn.commit()
    code, h = talkview.render_page("tok", iid, agents={}, registry=None)
    assert code == 200
    return iid, h


def _head(h):
    return h[h.index('<header class="hd">'):h.index("</header>")]


def test_button_sits_between_faces_and_views(page):
    _iid, h = page
    head = _head(h)
    btns = re.findall(r'<button[^>]*class="[^"]*\btk-tl\b[^"]*"[^>]*>', head)
    assert len(btns) == 1
    b = btns[0]
    assert 'title="대화 목록"' in b and 'aria-label="대화 목록"' in b
    assert 'aria-haspopup="dialog"' in b and 'aria-expanded="false"' in b
    assert head.index("</nav>") < head.index("tk-tl") < head.index("tk-views")


def test_button_is_not_inside_the_tab_row(page):
    _iid, h = page
    nav = re.search(r'<nav class="faces".*?</nav>', _head(h), re.S).group(0)
    assert "tk-tl" not in nav and "forum" not in nav


def test_forum_icon_once_in_the_head(page):
    _iid, h = page
    head = _head(h)
    assert head.count(">forum<") == 1
    assert re.search(r'class="[^"]*\btk-tl\b[^"]*"[^>]*>' + re.escape(ui.icon("forum")), head)


def test_panel_frame_is_in_the_page(page):
    _iid, h = page
    m = re.search(r'<div class="tk-tlp"[^>]*>', h)
    assert m and 'role="dialog"' in m.group(0) and "hidden" in m.group(0)
    assert 'aria-label="대화 목록"' in m.group(0)
    tlp = h[m.start():]
    assert f'data-src="{ui.base()}/sessions/talk"' in tlp
    assert "data-tl-q" in tlp and "data-tl-list" in tlp
    assert 'id="tl"' not in h                        # 페이지 로드 때 저절로 붙는 `#tl` 이 아니다 — 열 때 붙는다


def test_current_issue_rides_the_button(page):
    iid, h = page
    assert re.search(rf'class="[^"]*\btk-tl\b[^"]*"[^>]*data-iid="{iid}"|data-iid="{iid}"[^>]*class="[^"]*\btk-tl\b', _head(h))


def test_talklist_js_is_loaded_on_the_face(page):
    _iid, h = page
    assert ui.TALKLIST_JS in h


def test_panel_js_contract():
    js = ui.TALKLIST_JS
    for s in ("button.tk-tl", "aria-expanded", "aria-current", "esqSheet", "Escape", "pointerdown"):
        assert s in js, s


def test_css_hand_values():
    css = ui.TALK_CSS
    assert re.search(r"\.tk-tl\{[^}]*min-width:var\(--tap\)", css)
    assert re.search(r"\.tk-tlp\{[^}]*width:min\(400px", css)
    assert re.search(r"@media \(max-width:1179px\) and \(pointer:coarse\)\{[^@]*\.tk-tlp\{[^}]*height:92d?vh", css)


def test_talklist_panel_takes_a_root_id():
    h = talklist.panel("", "", rid="tk-tl")
    assert 'id="tk-tl"' in h and 'id="tl"' not in h
    assert 'id="tl"' in talklist.panel("", "")


# ── node 위 가짜 DOM — 데스크톱 펼침 판의 열기·닫기·지금 이슈 표시 ──

HARNESS = r"""
var fetches = [], listeners = {}, focused = [];
function El(name, extra){ var e = Object.assign({name: name, attrs: {}, dataset: {}, hidden: false, listeners: {}, children: [],
  addEventListener: function(t, f){ (this.listeners[t] = this.listeners[t] || []).push(f); },
  setAttribute: function(k, v){ this.attrs[k] = String(v); }, removeAttribute: function(k){ delete this.attrs[k]; },
  getAttribute: function(k){ return this.attrs[k] === undefined ? null : this.attrs[k]; },
  focus: function(){ focused.push(this.name); }, contains: function(t){ return t === this || this.children.indexOf(t) >= 0; },
  querySelector: function(){ return null; }, querySelectorAll: function(){ return []; },
  closest: function(){ return null; } }, extra || {}); return e; }
var rows = [El('row1', {dataset: {iid: '7'}}), El('row2', {dataset: {iid: '9'}})];
var input = El('input', {value: ''}), list = El('list');
Object.defineProperty(list, 'innerHTML', {set: function(v){ this.html = v; }, get: function(){ return this.html || ''; }});
list.querySelector = function(){ return null; };
var home = El('home', {dataset: {src: '/wd/sessions/talk'}, outerHTML: '<div id="tk-tl" class="tl-root"></div>'});
home.querySelector = function(s){ return s === 'input[data-tl-q]' ? input : s === '[data-tl-list]' ? list : null; };
home.querySelectorAll = function(s){ return /a\.tl-row/.test(s) ? rows : []; };
var wrap = El('wrap', {hidden: true});
wrap.querySelector = function(s){ return s === '.tl-root' ? home : null; };
wrap.contains = function(t){ return t === wrap || t === home || t === input; };
var btn = El('btn', {dataset: {iid: '7'}});
btn.attrs['aria-expanded'] = 'false';
var sheetOpen = false, sheetCall = null, sheetRoot = null, moCbs = [];
var sheetEl = {};
var engs = [];                                            // 공용 거르기 모듈 대역 — 판이 넘긴 엔진만 모은다
var window = {MutationObserver: function(cb){ moCbs.push(cb); this.observe = function(){}; this.disconnect = function(){}; },
  wdFilter: {mount: function(i, e){ engs.push(e); }},
  addEventListener: function(t, f){ (listeners['w:' + t] = listeners['w:' + t] || []).push(f); } };   // 손가락 막이(#20254)가 창에 건다
var document = {
  querySelector: function(s){ return s === '.tk-tlp' ? wrap : s === 'button.tk-tl' ? btn : s === '.sheet .tk-tls .tl-root' ? sheetRoot : s === '.sheet' ? sheetEl : null; },
  getElementById: function(){ return null; },
  addEventListener: function(t, f){ (listeners[t] = listeners[t] || []).push(f); } };
window.matchMedia = function(){ return {matches: typeof PHONE !== 'undefined' && PHONE}; };
if (typeof PHONE !== 'undefined' && PHONE) window.esqSheet = {isOpen: function(){ return sheetOpen; }, close: function(){ sheetOpen = false; },
  open: function(h, o){ sheetOpen = true; sheetCall = {html: h, opts: o}; sheetRoot = home; return true; }};
function fetchFn(u){ fetches.push(u); return new Promise(function(){}); }
new Function('window', 'document', 'fetch', 'matchMedia', 'navigator', 'esqSheet', 'MutationObserver', SRC)(window, document, fetchFn, window.matchMedia, {}, window.esqSheet, window.MutationObserver);
function fire(t, ev){ (listeners[t] || []).forEach(function(f){ f(ev); }); }
function click(){ (btn.listeners.click || []).forEach(function(f){ f({preventDefault: function(){}}); }); }
"""


def _node(body, phone=False):
    import json
    import shutil
    import subprocess
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음")
    js = (f"var SRC = {json.dumps(ui.TALKLIST_JS)}, PHONE = {json.dumps(phone)};\n" + HARNESS
          + "console.log(JSON.stringify((function(){\n" + body + "\n})()));")
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_desktop_panel_opens_loads_each_time_and_closes_with_escape():
    got = _node("""
      var r = {};
      r.init = [wrap.hidden, btn.attrs['aria-expanded']];
      click();
      r.open = [wrap.hidden, btn.attrs['aria-expanded'], focused.slice(), fetches.slice()];
      r.current = rows.map(function(x){ return x.attrs['aria-current'] || ''; });
      fire('keydown', {key: 'Escape', preventDefault: function(){}});
      r.esc = [wrap.hidden, btn.attrs['aria-expanded'], focused.slice(-1)[0]];
      click(); fire('pointerdown', {target: {}});
      r.outside = [wrap.hidden, btn.attrs['aria-expanded']];
      click();
      r.reopen = fetches.length;
      return r;
    """)
    assert got["init"] == [True, "false"]
    assert got["open"] == [False, "true", ["input"], ["/wd/sessions/talk"]]
    assert got["current"] == ["page", ""]                # 지금 이슈(7)만
    assert got["esc"] == [True, "false", "btn"]          # Esc 는 단추로 초점을 돌려준다
    assert got["outside"] == [True, "false"]
    assert got["reopen"] == 3                            # 열 때마다 새로 받는다 — 세 번 열었으니 세 번(옛 내용은 응답이 올 때까지 둔다)


def test_escape_in_the_filter_box_is_the_box_s_not_the_panel_s():
    """거르기 칸 안의 Esc 는 글이 있든 없든 칸 몫(공용 모듈 — 한 번 지우고 두 번째에 칸을 나간다, 이슈 #20007 판 3 판단 28) —
    판은 캡처 단계에서 비킨다. 칸 밖(칸을 나간 뒤)의 Esc 가 판을 닫는다."""
    got = _node("""
      var r = {}, box = {value: '대화', matches: function(s){ return s === 'input[data-wd-filter]'; }}, pd = 0;
      click();
      fire('keydown', {key: 'Escape', target: box, preventDefault: function(){ pd++; }});
      r.filled = [wrap.hidden, pd];
      box.value = '';
      fire('keydown', {key: 'Escape', target: box, preventDefault: function(){ pd++; }});
      r.empty = [wrap.hidden, pd];
      fire('keydown', {key: 'Escape', preventDefault: function(){ pd++; }});
      r.outside = [wrap.hidden, pd, focused.slice(-1)[0]];
      return r;
    """)
    assert got["filled"] == [False, 0]
    assert got["empty"] == [False, 0]
    assert got["outside"] == [True, 1, "btn"]


def test_escape_while_the_search_window_is_up_closes_only_the_window():
    """0건 줄 단추가 판 위에 검색 창을 연다 — 그때의 Esc 는 창을 닫는 것 하나다(창이 제 칸에서 받는다). 판은 비키고, 창이 닫힌
    뒤의 Esc 가 판을 닫는다(이슈 #20007 판 3 라이브 하네스 — 한 Esc 가 창과 판을 함께 닫아 칸이 사라졌다)."""
    got = _node("""
      var r = {}, up = true, pd = 0;
      window._sw = {isOpen: function(){ return up; }};
      click();
      fire('keydown', {key: 'Escape', target: {matches: function(){ return false; }}, preventDefault: function(){ pd++; }});
      r.up = [wrap.hidden, pd];
      up = false;
      fire('keydown', {key: 'Escape', preventDefault: function(){ pd++; }});
      r.down = [wrap.hidden, pd];
      return r;
    """)
    assert got["up"] == [False, 0]
    assert got["down"] == [True, 1]


def test_enter_opens_the_top_remaining_row_else_search_window():
    """Enter(설계 2.2) — 남은 맨 위 행을 행 클릭과 같은 길로 연다(판이 행 고름처럼 접힌다). 숨은 행은 건너뛰고, 행이 없으면
    null(모듈이 검색 창). 목록이 아직 그 글의 조각이 아니면 그 글로 받은 뒤 고른다(이슈 #20007 판 3 리뷰)."""
    got = _node("""
      var r = {}, clicks = [], total = null, rs = [];
      function row(n, hid){ var a = El(n, {hidden: !!hid, dataset: {iid: n}});
        a.click = function(){ clicks.push(n); fire('click', {target: {closest: function(){ return a; }}}); }; return a; }
      list.querySelector = function(s){ return s === '[data-wd-total]' ? total : null; };
      list.querySelectorAll = function(s){ return s === 'a.tl-row[data-iid]' ? rs : []; };
      wrap.contains = function(t){ return t === wrap || t === home || t === input || rs.indexOf(t) >= 0; };
      click();
      var eng = engs[0];
      total = El('t', {attrs: {'data-q': '대화', 'data-wd-total': '2'}});
      rs = [row('5', true), row('8'), row('9')];
      r.hit = [eng.top('대화'), clicks.slice(), wrap.hidden];
      click(); rs = [];
      r.none = [eng.top('대화'), wrap.hidden];
      input.value = '새 글';                                     // 칸의 글(모듈이 top 에 넘기는 글과 같다)
      var before = fetches.length, p = eng.top('새 글');           // 아직 옛 글의 조각 — 받고 나서 고른다
      r.stale = [typeof p.then, fetches.length - before, fetches.slice(-1)[0]];
      return r;
    """)
    assert got["hit"] == [False, ["8"], True]          # 숨은 5 건너뜀 · 행 클릭 길 · 판이 접힌다
    assert got["none"] == [None, False]                # 행이 없으면 검색 창(모듈) — 판은 그대로
    assert got["stale"] == ["function", 1, "/wd/sessions/talk?q=%EC%83%88%20%EA%B8%80"]


def test_phone_opens_the_full_height_sheet_and_esc_closes_it():
    got = _node("""
      var r = {};
      click();
      r.open = [sheetOpen, sheetCall.opts.full, sheetCall.opts.label, wrap.hidden, btn.attrs['aria-expanded'], fetches.length];
      r.shell = sheetCall.html.indexOf('tk-tls') >= 0 && sheetCall.html.indexOf('sclose') >= 0;
      fire('keydown', {key: 'Escape', preventDefault: function(){}});
      r.esc = [sheetOpen, btn.attrs['aria-expanded'], focused.slice(-1)[0]];
      return r;
    """, phone=True)
    assert got["open"] == [True, True, "대화 목록", True, "true", 1]      # 시트 92%(full) · 틀은 숨은 채 · 열 때 받는다
    assert got["shell"] is True
    assert got["esc"] == [False, "false", "btn"]


def test_phone_sheet_closed_by_scrim_returns_focus_to_the_button():
    got = _node("""
      click();
      sheetOpen = false;                                   // 스크림·끌어내림 — 껍데기가 직접 닫는다
      moCbs.forEach(function(f){ f(); });
      return [btn.attrs['aria-expanded'], focused.slice(-1)[0]];
    """, phone=True)
    assert got == ["false", "btn"]


def test_panel_root_does_not_borrow_the_timeline_class():
    """`.tl` 은 이슈 상세의 시간순 기록(세로선 `.tl::before`)이다 — 목록 뿌리가 그 이름을 쓰면 판 위에 세로선이 그어진다."""
    h = talklist.panel("", "")
    assert 'class="tl-root"' in h and 'class="tl"' not in h
    assert not re.search(r"\.tl-root\s*::?(before|after)", ui.CSS)


def test_panel_rows_keep_the_narrow_form_at_any_width():
    """판(데스크톱 `.tk-tlp`·폰 시트 `.tk-tls`)은 400px 안팎이라 넓은 창 꼴(꼬리 오른쪽 칸)이면 제목이 잘린다 — 판 안에서만 좁은 꼴로
    되돌린다. `/sessions` 의 줄 규칙(`@media (min-width:700px)` 안)은 그대로다."""
    css = ui.CSS
    assert re.search(r"\.tk-tlp \.tl-row,\.tk-tls \.tl-row\{grid-template-columns:20px minmax\(0,1fr\) auto\}", css)
    assert re.search(r"\.tk-tlp \.tl-m,\.tk-tls \.tl-m\{grid-column:2;grid-row:2;", css)
    wide = css[css.index("@media (min-width:700px){\n  .tl-row{"):]
    wide = wide[:wide.index("\n}\n")]
    assert "tk-tlp" not in wide and "grid-column:3;grid-row:1" in wide
