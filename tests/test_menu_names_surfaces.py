"""메뉴 자리의 이름 꼴(이슈 #20485 판 3 4-5 판 A) — 두 줄 접기, 레일 지금 줄 입구, 가름선, 시트 줄, 드로어 읽개.

드로어 읽개(시트 `readMenu`·`readTeamMenu`, 메뉴 숫자 `draw`, 글자 표 `whichHtml`, 조수 「돌아갈 곳」 이름, 단계 셸 탭 이름)와
데스크톱 셸 `rail()` 의 입구 옮기기는 node 위 가짜 문서로 동작을 잰다. 진짜 브라우저 꼴(두 줄 높이, 칸 크기)은 Task 8 하네스가 잰다."""
import json
import re
import shutil
import subprocess

import pytest

import console  # noqa: F401
import ui


@pytest.fixture
def mine(monkeypatch):
    for n in ("_NAMES", "_TABS", "_MINE", "_HOME", "_TOOLS", "MANIFEST", "MANIFEST_URL"):
        monkeypatch.setattr(ui, n, getattr(ui, n))
    ui.set_mine(["/issues", "/decisions", "/merge", "/infra"])
    ui.set_names({"/merge": "머지 큐 기다리는 요청"}, {"/merge": "머지"})


def test_drawer_rows_wrap_the_name(mine):
    html = ui.drawer("/issues")
    assert '<span class="dlb" title="머지 큐 기다리는 요청">머지 큐 기다리는 요청</span>' in html


def test_rail_current_row_has_the_rename_entry(mine):
    html = ui.drawer("/merge")
    m = re.search(r'<div class="ritem"><a class="ditem[^"]*on"[^>]*href="/merge".*?</a>(<a class="dren"[^>]*>)', html, re.S)
    assert m and 'href="/settings/menu?rename=%2Fmerge"' in m.group(1)
    assert 'aria-label="「머지 큐 기다리는 요청」 이름 바꾸기"' in m.group(1)
    assert html.count('class="ritem"') == 1 and html.count('class="dren"') == 1
    assert 'class="ritem"' not in ui.drawer("/settings/menu") and 'class="ritem"' not in ui.drawer("/nowhere")
    assert 'class="ritem"' not in ui.drawer("/search")
    ui.set_mine([])
    assert 'rename=%2Fmerge' in ui.drawer("/merge")                       # 기본 모양에서도(판단 71)


def test_separator_before_search(mine):
    html = ui.drawer("/issues")
    assert re.search(r'<div class="dsep tfold" aria-hidden="true"></div><a class="ditem sub tfold"[^>]*href="/search"', html)


def test_bottom_tab_cell_uses_the_short_name(mine):
    nav = ui.nav("/issues")
    assert '<span class="ntl" title="머지 큐 기다리는 요청">머지</span>' in nav and '<span class="ntl">검색</span>' in nav
    assert '<span class="ntl">메뉴</span>' in nav and ' class="tl"' not in nav      # 셸 `.tl`(시간순 기록 세로선)과 겹치지 않는다(P8)


def test_two_line_clamp_css():
    team, shell = ui.TEAM_CSS, ui.CSS
    assert "white-space:nowrap;text-overflow:ellipsis" not in team
    for css, sel in ((team, r"nav \.ntl"), (shell, r"\.dlb"), (shell, r"\.sgl")):
        rule = re.search(sel + r"[^{]*\{[^}]*\}", css).group(0)
        assert "-webkit-line-clamp:2" in rule and "line-height:1.25" in rule, sel


def test_rename_entry_css():
    css = ui.CSS
    assert re.search(r"\.ritem\{[^}]*position:relative", css)
    assert re.search(r"\.dren\{[^}]*opacity:0", css)
    assert re.search(r"\.ritem:hover \.dren,\.ritem:focus-within \.dren\{[^}]*opacity:1", css)
    assert re.search(r"@media \(pointer:coarse\)\{[^}]*\.dren\{display:none\}", css)
    assert re.search(r"\.dsep\{height:1px;background:var\(--border\);margin:4px 8px\}", css)
    # 내 메뉴 시트 「보기·고치기」 탭의 줄 — 네 줄이 같은 꼴(셸 `.sscope`, 이슈 #20677)이라 제 색이나 높이를 따로 두지 않는다
    assert 'class="sscope sh-ren"' in ui.SHEET_JS and ".sh-ren" not in ui.TEAM_CSS
    assert re.search(r"\.sscope\{[^}]*min-height:4[4-9]px", css)


def test_sheet_contract():
    js = ui.SHEET_JS
    assert "내 메뉴 — 다섯째~여덟째" in js and "sh-ren" in js and "'?rename=' + encodeURIComponent(" in js
    assert '<span class="sgl">' in js


# ── node 위 가짜 문서 — 드로어 읽개 ─────────────────────────────────────────

# 가짜 요소: E(태그, 클래스, 속성, 자식, 글). querySelector 는 `태그.클래스.클래스` 꼴 하나만 깊이 우선으로 찾는다.
_FAKE = r"""
function E(tag, cls, attrs, kids, text){
  var e = {tagName: tag.toUpperCase(), className: cls || '', attrs: attrs || {}, children: kids || [], parentNode: null};
  e.childNodes = (text ? [{nodeType: 3, nodeValue: text}] : []).concat(e.children);
  e.children.forEach(function(c){ c.parentNode = e; });
  e.textContent = text || '';
  Object.defineProperty(e, 'firstChild', {get: function(){ return e.childNodes[0] || null; }});
  e.childNodes.forEach(function(c, i){ Object.defineProperty(c, 'nextSibling', {configurable: true, get: function(){ return e.childNodes[i + 1] || null; }}); });
  e.target = e.attrs.target || '';
  e.classList = {contains: function(c){ return (' ' + e.className + ' ').indexOf(' ' + c + ' ') >= 0; },
                 toggle: function(c, on){ var has = e.classList.contains(c); if (on && !has) e.className = (e.className + ' ' + c).trim();
                   if (!on && has) e.className = (' ' + e.className + ' ').replace(' ' + c + ' ', ' ').trim(); }};
  e.getAttribute = function(k){ return k in e.attrs ? e.attrs[k] : null; };
  e.setAttribute = function(k, v){ e.attrs[k] = String(v); };
  e.removeAttribute = function(k){ delete e.attrs[k]; };
  e.hasAttribute = function(k){ return k in e.attrs; };
  e.matches = function(sel){ return sel.split(',').some(function(s){
    var p = s.trim().split('.'), t = p.shift();
    return (!t || e.tagName === t.toUpperCase()) && p.every(function(c){ return e.classList.contains(c); }); }); };
  e.querySelector = function(sel){
    for (var i = 0; i < e.children.length; i++) {
      var c = e.children[i];
      if (c.matches && c.matches(sel)) return c;
      var d = c.querySelector && c.querySelector(sel);
      if (d) return d;
    }
    return null;
  };
  e.querySelectorAll = function(sel){
    var out = [];
    (function walk(n){ n.children.forEach(function(c){ if (c.matches(sel)) out.push(c); walk(c); }); })(e);
    return out;
  };
  return e;
}
function row(href, cls, name, attrs){
  var a = Object.assign({href: href}, attrs || {});
  return E('a', 'ditem' + (cls ? ' ' + cls : ''), a, [E('span', 'msr', {}, [], 'x'), E('span', 'dlb', {title: name}, [], name)]);
}
function ritem(a, ren){ return E('div', 'ritem', {}, [a, E('a', 'dren', {href: ren, 'aria-label': 'r'}, [E('span', 'msr', {}, [], 'edit_note')])]); }
"""


def _run(js):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — 드로어 읽개 동작 검사를 건너뛴다")
    p = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def _sheet(body, base="/wd"):
    """`web/sheet.js` 를 test_sheet_talk 의 가짜 문서에 싣되 드로어만 이 파일의 가짜 요소로 바꾼다(내 메뉴 모양)."""
    from test_sheet_talk import HARNESS
    old = "var drawer = { children: [], classList: CL(), querySelector: function(){ return null; } };"
    assert old in HARNESS
    b = base
    drawer = (f"var DR = E('aside', 'drawer', {{}}, ["
              f"row('{b}/issues', '', '이슈'), row('{b}/decisions', '', '결정'), row('{b}/plan', '', '일정'), row('{b}/infra', '', '인프라'),"
              f"ritem(row('{b}/merge', 'on', '머지 큐 기다리는 요청'), '{b}/settings/menu?rename=%2Fmerge'),"
              f"E('button', 'dtools', {{}}, [], '도구 모두'), E('div', 'dsect tfold', {{'data-g': '{b}/settings'}}, [], '설정 묶음'),"
              f"row('{b}/keys', 'sub tfold', '단축키'), E('div', 'dsep tfold', {{'aria-hidden': 'true'}}),"
              f"row('{b}/search', 'sub tfold', '검색', {{'data-quick': '1'}}),"
              f"row('{b}/settings/menu', 'sub tfold', '내 메뉴 고치기', {{'data-edit': '1'}})]);")
    harness = HARNESS.replace(old, drawer + " var drawer = DR;")
    nav = [[f"{b}/issues", False], [f"{b}/decisions", False], [f"{b}/plan", False], [f"{b}/infra", False]]
    js = (f"var SRC = {json.dumps(ui.SHEET_JS)}, MODE = ['mine'], BASE = {json.dumps(base)}, NAVLINKS = {json.dumps(nav)};\n"
          + _FAKE + harness + "(async function(){\n" + body + "\n})().then(function(r){ console.log(JSON.stringify(r)); });")
    return _run(js)


def test_sheet_reads_the_wrapped_current_row_and_offers_its_rename():
    got = _sheet("""
      var REN = /<a class="sscope sh-ren" href="([^"]*)">[\\s\\S]*?<span class="ssl">([^<]*)<\\/span>/;
      openMenuByTap();
      var t = html; tapTab('fn'); var a = stage.innerHTML;
      window.esqSheet.menu('/wd/plan'); var b = html;            // 하단 칸을 길게 눌러 열면 그 탭이 먼저 선다
      window.esqSheet.menu('/wd/search'); var c = html; tapTab('fn'); var c2 = stage.innerHTML;
      window.esqSheet.menu('/wd/settings/menu'); var d = html; tapTab('fn'); var d2 = stage.innerHTML;
      return {foot: t.indexOf('내 메뉴 — 다섯째~여덟째') >= 0, name: t.indexOf('<span class="sgl">머지 큐 기다리는 요청</span>') >= 0,
              ren: (REN.exec(a) || []).slice(1),
              tab: (REN.exec(b) || []).slice(1),
              quick: (c + c2).indexOf('sh-ren') >= 0, edit: (d + d2).indexOf('sh-ren') >= 0, top: t.indexOf('sh-ren') >= 0,
              keys: t.indexOf('<span class="sgl">단축키</span>') >= 0, order: a.indexOf('sh-ren') < a.indexOf('smedit')};
    """)
    assert got == {"foot": True, "name": True,
                   "ren": ["/wd/settings/menu?rename=%2Fmerge", "「머지 큐 기다리는 요청」 이름 바꾸기"],
                   "tab": ["/wd/settings/menu?rename=%2Fplan", "「일정」 이름 바꾸기"],
                   "quick": False, "edit": False, "top": False, "keys": True, "order": True}


def _menucnt(body):
    from test_menucnt_js import _DOM
    js = (_DOM + """
nav = box([['/issues', '', '이슈'], [null, 'nmenu', '메뉴']]);
var R = El('ditem on', '/merge', '머지 큐 기다리는 요청'), W = El('ritem');
W.children = [R, El('dren', '/settings/menu?rename=%2Fmerge')];
W.querySelector = function(q){ return q === 'a.ditem' ? R : null; };
drawer = box([['/issues', 'ditem', '이슈'], [null, 'dtools', '도구 모두']]); drawer.children.push(W);
say = {at: 7, n: {'/issues': 2, '/merge': 3}};
""" + str(ui.MENUCNT_JS) + "\n(async function(){ var out = {};\n" + body
          + "\nconsole.log(JSON.stringify(out)); process.exit(0); })().catch(function(e){ console.error(e); process.exit(1); });")
    return _run(js)


def test_menu_count_lands_on_the_wrapped_current_row():
    r = _menucnt("await run(0); out.cur = seen(R); out.menu = all(nav)['메뉴'];")
    assert r == {"cur": "3|손댈 것 3건", "menu": "3|3건"}


def _fn(js, name):
    i = js.index("function " + name + "(")
    depth, j = 0, js.index("{", i)
    for k in range(j, len(js)):
        depth += {"{": 1, "}": -1}.get(js[k], 0)
        if depth == 0:
            return js[i:k + 1]
    raise AssertionError(name)


def test_key_table_names_the_wrapped_rows():
    js = ui.KEYS_JS
    src = "\n".join(_fn(js, n) for n in ("esc2", "kb", "textOf", "nameOf", "whichHtml"))
    out = _run(_FAKE + """
var dr = E('aside', 'drawer', {}, [row('/issues', '', '이슈', {'data-hk': 'i'}), ritem(row('/merge', 'on', '머지 큐 기다리는 요청', {'data-hk': 'm'}), '/r'),
  E('div', 'dsect', {}, [E('span', 'msr', {}, [], 'build')], ' 설정'), row('/keys', 'sub', '단축키')]);
var document = {documentElement: E('html', 'mine'), querySelector: function(){ return dr; }};
""" + src + "\nconsole.log(JSON.stringify(whichHtml()));")
    assert "<span>머지 큐 기다리는 요청</span>" in out and "<span>이슈</span>" in out and "<h3>설정</h3>" in out
    assert "<span>단축키</span>" in out and '<p class="on"><kbd>m</kbd>' in out


def test_secretary_way_back_reads_the_name_span():
    from test_secretary_js import _flow
    r = _flow("""await run(0);
at('/merge'); drawerOn = El('ditem on'); drawerOn.children = [El('msr', {}, 'merge'), El('dlb', {}, '머지 큐 기다리는 요청')];
M.from(); out.b = JSON.parse(store['wd.sec.from']);""", setup="say = board();")
    assert r["b"] == {"url": "/merge", "name": "머지 큐 기다리는 요청"}


def test_stage_tab_name_reads_the_short_name_cell():
    out = _run(_FAKE + _fn(ui.STAGE_JS, "label") + """
var a = E('a', '', {href: '/merge'}, [E('span', 'ic msr', {}, [], 'merge'), E('span', 'ntl', {title: '머지 큐 기다리는 요청'}, [], '머지')]);
var s = E('a', 'nsearch', {href: '/search'}, [E('span', 'ic msr', {}, [], 'search'), E('span', 'ntl', {}, [], '검색')]);
var old = E('a', '', {href: '/x'}, [E('span', 'ic msr', {}, [], 'home')], '지금');
console.log(JSON.stringify([label(a), label(s), label(old)]));""")
    assert out == ["머지 큐 기다리는 요청", "검색", "지금"]


def test_desk_rail_moves_the_rename_entry_with_the_current_row():
    """데스크톱 셸은 `rail()` 이 `.on` 을 칸마다 옮긴다(P12) — 입구(`.ritem`·`.dren`)도 함께 옮기고, 화면 줄이 아니면 걷는다."""
    src = _fn(ui.DESK_JS, "renSync")
    out = _run(_FAKE + r"""
var made = [];
var document = {createElement: function(t){ var e = E(t, ''); made.push(e); return e; }};
var window = {WD_BASE: '/wd'};
function fix(dr){   /* 가짜 요소에 넣기·빼기 */
  dr.insertBefore = function(n, ref){ if (n.parentNode) n.parentNode.removeChild(n); var i = dr.children.indexOf(ref); dr.children.splice(i, 0, n); n.parentNode = dr; };
  dr.removeChild = function(n){ dr.children.splice(dr.children.indexOf(n), 1); n.parentNode = null; };
  return dr;
}
function wrapOps(e){
  e.appendChild = function(n){ if (n.parentNode) n.parentNode.removeChild(n); e.children.push(n); n.parentNode = e; return n; };
  e.removeChild = function(n){ e.children.splice(e.children.indexOf(n), 1); n.parentNode = null; };
  e.insertBefore = function(n, ref){ if (n.parentNode) n.parentNode.removeChild(n); e.children.splice(e.children.indexOf(ref), 0, n); n.parentNode = e; };
  Object.defineProperty(e, 'innerHTML', {set: function(v){ e.html = v; }, get: function(){ return e.html || ''; }});
}
var I = row('/wd/issues', 'on', '이슈'), M = row('/wd/merge', '', '머지 큐 기다리는 요청'),
    S = row('/wd/search', 'sub', '검색'), X = row('/wd/settings/menu', 'sub', '내 메뉴 고치기', {'data-edit': '1'}),
    O = row('https://ext.test/', 'sub', '바깥', {target: '_blank'});
var dr = fix(E('aside', 'drawer', {}, [ritem(I, '/wd/settings/menu?rename=%2Fissues'), M, S, X, O]));
wrapOps(dr.children[0]);
var oc = document.createElement; document.createElement = function(t){ var e = oc(t); wrapOps(e); return e; };
""" + src + r"""
function shape(){ return dr.children.map(function(c){ return c.className === 'ritem'
  ? ['ritem', c.children[0].getAttribute('href'), c.children[1].getAttribute('href'), c.children[1].getAttribute('aria-label'), c.children[1].getAttribute('title')]
  : c.getAttribute('href'); }); }
var r = {};
M.classList.toggle('on', true); I.classList.toggle('on', false); renSync(dr, M, '/merge'); r.merge = shape();
renSync(dr, M, '/merge'); r.again = shape().length;
S.classList.toggle('on', true); renSync(dr, S, '/search'); r.search = shape();
renSync(dr, X, '/settings/menu'); r.edit = shape();
renSync(dr, O, ''); r.ext = shape();
renSync(dr, null, ''); r.none = shape();
console.log(JSON.stringify(r));""")
    plain = ["/wd/issues", "/wd/merge", "/wd/search", "/wd/settings/menu", "https://ext.test/"]
    assert out["merge"] == ["/wd/issues", ["ritem", "/wd/merge", "/wd/settings/menu?rename=%2Fmerge",
                                           "「머지 큐 기다리는 요청」 이름 바꾸기", "「머지 큐 기다리는 요청」 이름 바꾸기"],
                            "/wd/search", "/wd/settings/menu", "https://ext.test/"]
    assert out["again"] == 5
    assert out["search"] == out["edit"] == out["ext"] == out["none"] == plain


def test_desk_shell_retitles_open_tabs_when_a_menu_name_changes():
    """메뉴 이름을 저장하면 셸이 옛 메뉴 이름을 쓰던 탭과 열린 화면 제목만 바꾼다 — 화면이 스스로 지은 제목은 둔다. 공장 이름으로 돌아가는 것도 같다."""
    out = _run(r"""
function doc(h, title){ return {title: title, h: {textContent: h, children: []}, querySelector: function(){ return this.h; }}; }
var a = {key: '/batch', name: '배치', frame: {}, d: doc('배치', '배치 · 관제소')}, b = {key: '/batch', name: '배치 3건', frame: {}, d: doc('배치 3건', '배치 3건')},
    c = {key: '/batch', name: '배치', frame: null}, e = {key: '/merge', name: '배치', frame: null};
var tabs = [a, b, c, e], menu = [['/batch', '배치', 'x'], ['/merge', '머지 큐', 'y'], ['/live', '관전', 'z']];
function win(t){ return t.d ? {document: t.d} : null; }
function squash(s){ return String(s).trim(); }
""" + _fn(ui.DESK_JS, "retitle") + r"""
function now(){ return [tabs.map(function(t){ return t.name; }), a.d.h.textContent, a.d.title, a.frame.title, b.d.h.textContent, menu.map(function(m){ return m[1]; })]; }
var r = [];
retitle({'/batch': '<b>배치</b>', '/merge': '머지 큐'}); r.push(now());
retitle({'/batch': '배치', '/merge': '머지 큐'}); r.push(now());
console.log(JSON.stringify(r));""")
    assert out[0] == [["<b>배치</b>", "배치 3건", "<b>배치</b>", "배치"], "<b>배치</b>", "<b>배치</b> · 관제소", "<b>배치</b>", "배치 3건",
                      ["<b>배치</b>", "머지 큐", "관전"]]
    assert out[1] == [["배치", "배치 3건", "배치", "배치"], "배치", "배치 · 관제소", "배치", "배치 3건", ["배치", "머지 큐", "관전"]]
