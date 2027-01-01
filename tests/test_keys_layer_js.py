"""web/keys.js 의 DOM 없는 순수 부분(이슈 #2345 — 키 층). 글자 하나 키의 안내 글을 짓는 함수만 잰다 — 키가 실제로 먹는지는
tests/live/keys.mjs 가 잰다.

node 위에서 키 자산 원문(`ui.KEYS_JS`)을 그대로 돌린다(`tests/test_search_js.py` 와 같은 방식). 키 자산은 늘 실리는 키 바탕
(`window._kb0`)이 없으면 서지 않으므로 그 원문(`ui.KBDBASE_JS` — 키 글자 읽기 `ch` 도 거기 산다)을 먼저 돌리고, 문서·위치는
듣개를 다는 데 필요한 만큼만 흉내 낸다.
node 가 없으면 건너뛴다."""
import json
import os
import shutil
import subprocess

import pytest

import ui

_STUB = """
var noop = function(){};
var el = {classList: {add: noop, remove: noop, contains: function(){ return false; }}};
var document = {documentElement: el, body: el, addEventListener: noop,
                querySelector: function(){ return null; }, querySelectorAll: function(){ return []; }};
var W = {addEventListener: noop};
var location = {hash: '', pathname: '/', search: ''};
(new Function('window', 'document', %s))(W, document);
(new Function('window', 'document', 'location', %s))(W, document, location);
var P = W._keyActs.pure;
"""


def _run(body):
    """키 자산을 대역 위에 올린 뒤 `body`(마지막에 console.log 로 JSON 한 줄)를 돌려 그 값을 돌려준다."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — keys.js 순수 함수 검사를 건너뛴다")
    js = _STUB % (json.dumps(ui.KBDBASE_JS), json.dumps(ui.KEYS_JS)) + body
    p = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=30)   # 키 표가 커서 -e 인자 한도(128KB)를 넘는다
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def _pure(expr):
    """`P` = window._keyActs.pure 위에서 `expr` 을 돌려 그 값을 돌려준다."""
    return _run("console.log(JSON.stringify(P.%s));" % expr)


def test_miss_text_shows_typed_and_read_letter():
    """판단 38 — `g` 다음 글자에 갈 화면이 없으면 그 글자를 적는다. 한글 자판이면 친 글자와 읽은 글자를 함께(「ㅁ(a)」)."""
    assert _pure("missText('7','7')") == ("<kbd>g</kbd> 다음 「7」 — 이 글자에 갈 화면이 없다 · 글자 표는 <kbd>g</kbd> 를 누르고"
                                          " 잠깐 기다린다")
    assert "「ㅁ(a)」" in _pure("missText('ㅁ','a')")
    assert "「a」" in _pure("missText('A','a')")            # 대문자(Shift)도 ASCII 한 글자 — 읽은 글자만
    assert "「a」" in _pure("missText('Process','a')")      # 이름 있는 키(입력기 Process)는 글자가 아니다 — 읽은 글자만


def test_r_text_variants():
    """판단 24·40 — `r` 이 갈 글 칸이 없을 때. 상세 칸이 안 보이는 목록 화면이면 이슈를 열면 칸이 있다고 잇는다."""
    assert _pure("rText(false)") == "<kbd>r</kbd> — 이 화면에 지금 보이는 글 칸이 없다"
    assert _pure("rText(true)").endswith(" · <kbd>Enter</kbd> 로 이슈를 열면 댓글·결정 칸이 있다")
    assert _pure("rText(true)").startswith(_pure("rText(false)"))


def test_labels_are_stable_from_40_slots():
    """판단 12·33 — 표지 글자는 늘 40칸 기준으로 지어 차례대로 준다. 표지 수가 바뀌어도 앞쪽 글자가 같고, 앞자리가 겹치지 않는다."""
    a, b = _pure("labels(20,'sadfjklewcmpgh')"), _pure("labels(24,'sadfjklewcmpgh')")
    assert a == b[:20] and len(set(b)) == 24
    assert all(not y.startswith(x) for x in b for y in b if x != y)    # 앞자리 겹침 없음
    many = _pure("labels(60,'sadfjklewcmpgh')")                         # 40칸을 넘으면 그 수로 — 여전히 겹침 없음
    assert len(set(many)) == 60 and all(not y.startswith(x) for x in many for y in many if x != y)
    # 40칸 기준 — 한 글자 s·a 는 두 글자의 앞자리로 쓰이고, (길이, 글자) 차례라 첫 셋은 c·d·e(시안 표지 꼴 그대로)
    assert _pure("labels(3,'sadfjklewcmpgh')") == ["c", "d", "e"]
    assert b[11:13] == ["w", "aa"]


def test_label_of_each_target_does_not_move_with_total():
    """판단 12 「내용에 안 흔들림」 — 대상 i 의 표지 글자는 대상 수와 무관하다. 40칸을 넘어 41·54·67 로 띠를 건너도 앞 대상의
    글자가 그대로고(옛 꼴은 띠가 바뀔 때마다 모든 글자가 다시 섞였다), 40칸 안 앞 39 칸은 40칸 기준 글자 그대로다."""
    c = "'sadfjklewcmpgh'"
    a, b, d = _pure(f"labels(41,{c})"), _pure(f"labels(54,{c})"), _pure(f"labels(67,{c})")
    assert a == b[:41] == d[:41] and b == d[:54]
    assert _pure(f"labels(39,{c})") == _pure(f"labels(20,{c})") + d[20:39]
    assert d[:39] == _pure(f"labels(40,{c})")[:39]
    for xs in (a, b, d):
        assert len(set(xs)) == len(xs) and all(not y.startswith(x) for x in xs for y in xs if x != y)
    big = _pure(f"labels(300,{c})")
    assert big[:67] == d and len(set(big)) == 300 and all(not y.startswith(x) for x in big for y in big if x != y)


def test_hint_keys_read_physical_code():
    """Review Focus 1 — 한글 자판에서도 표지 글자는 물리 자리로 읽는다(ch()). `ㄴ`(KeyS)는 `s`."""
    assert _pure("ch({key:'ㄴ',code:'KeyS'})") == "s"
    assert _pure("ch({key:'Process',code:'KeyR'})") == "r"
    assert _pure("ch({key:';',code:'Semicolon'})") == ";"


def test_grace_text():
    """판단 32 — 숫자 답은 바로 보내지 않고 상태 줄에 남은 초를 센다."""
    assert _pure("graceText('2','일부만 봤다',10)") == ("2번 「일부만 봤다」로 답한다 — <b>10</b>초 뒤 보낸다 · "
        "<kbd>Esc</kbd> 되돌리기 · <kbd>Enter</kbd> 지금 보내기")
    assert _pure("graceText('1','a<b',3)").startswith("1번 「a&lt;b」로 답한다 — <b>3</b>초")   # 단추 글은 걸러 넣는다
    assert _pure("graceText('','되돌림',10)").startswith("「되돌림」 — <b>10</b>초 뒤 보낸다")     # 번호 없는 답(u 되돌림)


_GRACE = """
var T = [], sent = [], undone = 0, hid = false, L = {}, found = {};
function tick(n){ for (var i = 0; i < n; i++) T.forEach(function(f){ if (f) f(); }); }
var env = {setInterval: function(f){ T.push(f); return T.length - 1; }, clearInterval: function(i){ T[i] = null; },
           contains: function(b){ return !b.gone; }, refind: function(c){ return found[c.action + '|' + c.value] || null; },
           submit: function(b){ sent.push(b.value); }, show: noop, done: noop, undo: function(){ undone++; },
           listen: function(t, f){ L[t] = f; }, hidden: function(){ return hid; }};
function btn(v){ return {value: v}; }
function info(v){ return {n: v, label: 'x', action: '/d/1/answer', name: 'opt', value: v}; }
var G = P.graceMachine(env), out = {};
"""


def test_grace_state_machine():
    """판단 32·Review Focus 3 — 유예 상태는 하나. 10초 뒤 한 번 보내고, Esc·화면 가려짐·떠남은 버리고, 새 숫자는 앞 것을
    갈아 치우고, 누른 단추가 문서에서 빠졌으면 같은 폼을 다시 찾아 보내되 못 찾으면 보내지 않는다."""
    r = _run(_GRACE + """
var b1 = btn('1'); G.start(b1, info('1')); tick(9); out.early = sent.slice(); tick(1); out.ten = sent.slice();
tick(10); out.after = sent.slice(); out.on = G.on();
sent = []; G.start(btn('2'), info('2')); out.esc = G.cancel(); tick(10); out.escSent = sent.slice(); out.undone = undone;
out.escAgain = G.cancel();
sent = []; G.start(btn('2'), info('2')); G.start(btn('3'), info('3')); out.enter = G.now(); tick(20); out.swap = sent.slice();
sent = []; undone = 0; var g = btn('4'); G.start(g, info('4')); g.gone = true; tick(10); out.gone = sent.slice(); out.goneUndo = undone;
sent = []; var g2 = btn('5'); G.start(g2, info('5')); g2.gone = true; found['/d/1/answer|5'] = btn('5'); tick(10); out.refound = sent.slice();
sent = []; G.start(btn('6'), info('6')); hid = true; L.visibilitychange(); hid = false; tick(10); out.hidden = sent.slice();
sent = []; G.start(btn('7'), info('7')); hid = false; L.visibilitychange(); tick(10); out.visible = sent.slice();
sent = []; G.start(btn('8'), info('8')); L.pagehide(); tick(10); out.pagehide = sent.slice();
out.nowIdle = G.now();
console.log(JSON.stringify(out));
""")
    assert r["early"] == [] and r["ten"] == ["1"] and r["after"] == ["1"] and r["on"] is False
    assert r["esc"] is True and r["escSent"] == [] and r["undone"] == 1 and r["escAgain"] is False
    assert r["enter"] is True and r["swap"] == ["3"]                   # 두 번 보내지 않는다 — 앞 숫자는 갈아 치워졌다
    assert r["gone"] == [] and r["goneUndo"] == 1                      # 단추도 같은 폼도 없으면 보내지 않고 되돌림을 알린다
    assert r["refound"] == ["5"]
    assert r["hidden"] == [] and r["visible"] == ["7"] and r["pagehide"] == []
    assert r["nowIdle"] is False                                       # 유예가 없으면 Enter 를 먹지 않는다


def test_when_ok_tokens():
    """? 겹침의 「이 화면에서 되는 키」 판정(#2345 판단 17, 키 표 `when`) — 빈 값은 늘, CSS 선택자는 문서에 하나라도 있으면,
    `rows` 는 행 모집단이 있을 때(대역은 비어 있다), 선택자가 틀려도 던지지 않고 거짓."""
    got = _run("""
document.querySelector = function(s){ if (s === '[bad') throw new Error('syntax'); return s === '.x' ? {} : null; };
console.log(JSON.stringify([P.whenOk(''), P.whenOk('.x'), P.whenOk('.y'), P.whenOk('rows'), P.whenOk('[bad')]));
""")
    assert got == [True, True, False, False, False]


def test_when_ok_desk_pane_selector():
    """칸과 묶음 줄(#20156 설계 7절)의 `when` 은 낱말이 아니라 선택자다 — 셸이 받은 칸 문서(`<html data-wd-pane>`)에서만 참이고,
    셸 없이 연 칸 주소·폰·브라우저 탭(속성 없음)에서는 거짓. 그래서 `keys.js` 를 안 고친다."""
    got = _run("""
var on = false;
document.querySelector = function(s){ return s === 'html[data-wd-pane]' && on ? {} : null; };
var a = P.whenOk('html[data-wd-pane]'); on = true; var b = P.whenOk('html[data-wd-pane]');
console.log(JSON.stringify([a, b]));
""")
    assert got == [False, True]


_TABLE = {
    "groups": ["어디서나", "결정"],
    "rows": [
        {"k": ["z"], "or": [], "g": "어디서나", "d": "집중 보기", "w": "", "at": ""},
        {"k": ["m"], "or": [], "g": "어디서나", "d": "화면 마킹", "w": ".topmark", "at": ""},
        {"k": ["d"], "or": [], "g": "결정", "d": "기본값으로 답", "w": "form.def", "at": "기본값이 있는 결정"},
    ],
    "folds": [{"t": "코드 화면에서만",
               "rows": [{"k": ["t"], "or": [], "g": "", "d": "트리 거르기", "w": ".coderail", "at": ""}]}],
}


def _groups(q, present=()):
    return _run("""
W._WDKEYS = %s; var HAVE = %s;
document.querySelector = function(s){ return HAVE.indexOf(s) >= 0 ? {} : null; };
console.log(JSON.stringify(P.helpGroups(%s)));
""" % (json.dumps(_TABLE, ensure_ascii=False), json.dumps(list(present)), json.dumps(q)))


def test_help_groups_this_screen_and_filter():
    """판단 17 — 거르기 칸이 비면 이 화면에서 되는 줄만(묶음 차례는 표의 groups), 치면 다른 화면 줄도 「 · 자리」를 달고
    나온다. 접이(코드 화면·검색 창)는 화면과 무관하게 서고(시안 캡처 help-1280 — 이슈 화면에도 「코드 화면에서만 — 21개」),
    거르기에 걸린 줄만 남는다."""
    g = _groups("")
    assert [x["g"] for x in g] == ["어디서나", "코드 화면에서만"]
    assert [r["d"] for r in g[0]["rows"]] == ["집중 보기"] and g[1].get("fold")
    g = _groups("", present=(".topmark", "form.def"))
    assert [x["g"] for x in g][:2] == ["어디서나", "결정"] and len(g[0]["rows"]) == 2
    g = _groups("답")                                         # 이 화면에 없는 결정 줄 — 자리를 달고 나온다
    assert g == [{"g": "결정", "rows": [{"k": ["d"], "or": [], "d": "기본값으로 답 · 기본값이 있는 결정"}]}]
    assert _groups("마킹")[0]["rows"][0]["d"] == "화면 마킹"    # 자리(at)가 비면 붙이지 않는다
    assert _groups("코드")[0]["g"] == "코드 화면에서만"           # 묶음 이름으로도 걸린다
    assert _groups("Z")[0]["rows"][0]["k"] == ["z"]              # 소문자 비교
    assert _groups("인쇄") == []



def test_key_for_fills_templates():
    """판단 14·45 — 툴팁 끝 키와 익히기 알림이 읽는 `keyFor(el)`. 화면이 단 `data-kbd` 가 먼저, 없으면 키 표 `acts` 의 첫 맞는
    선택자(키 안 `{hk}`·`{value}` 를 요소 값으로 채움). 「현 상태 유지」는 키 없이 덧글만. 맞는 것이 없으면 null."""
    import keytable
    body = ("W._WDKEYS=%s;"
            "function fake(a,s){return {nodeType:1,getAttribute:function(n){return n in a?a[n]:null;},"
            "matches:function(x){return s.indexOf(x)>=0;}};}"
            "var K=W._keyActs.keyFor;"
            "console.log(JSON.stringify([K(fake({'data-hk':'i'},['a.ditem[data-hk]'])),"
            "K(fake({value:'2'},['button[name=opt]:not(.sq)'])),"
            "K(fake({'data-kbd':'n','data-hk':'i'},['a.ditem[data-hk]'])),"
            "K(fake({value:'3'},['button.sq[name=opt]'])),"
            "K(fake({},[]))]));") % keytable.as_json()
    got = _run(body)
    assert got[0] == {"key": "g i", "note": ""}
    assert got[1] == {"key": "2", "note": ""}
    assert got[2] == {"key": "n", "note": ""}                    # 화면이 단 data-kbd 가 표보다 먼저
    assert got[3] == {"key": "", "note": "숫자 키 없음"}
    assert got[4] is None


# 판단 28 — 단축키를 꺼도 남는 키: Ctrl+K·Shift 두 번(검색 창)·행 메뉴 화살표. 끄면 키 자산(KEYS_JS_URL)이 안 실리므로
# 이 셋의 듣개는 셸 번들(SHELL_JS_PARTS)이나 화면이 늘 싣는 스크립트(ROWMENU_JS)에 있어야 한다. 셸 번들에서 이 셋이 기대는
# 조각(search·kbdbase·palette)만 그 순서대로 대역 문서 위에 올리고 키를 흘린다 — 키 자산은 싣지 않는다.
_DOC = """
var L = [], noop = function(){};
var body = {closest: function(){ return null; }, matches: function(){ return false; }, tagName: 'BODY'};
var document = {documentElement: {classList: {add: noop}}, body: body, activeElement: body,
  addEventListener: function(t, f, c){ L.push([t, f, !!c]); },
  querySelector: function(){ return null; }, querySelectorAll: function(){ return []; }};
function fire(t, o){
  var e = {type: t, target: document.activeElement, defaultPrevented: false, repeat: false,
           preventDefault: function(){ this.defaultPrevented = true; }, stopPropagation: noop};
  for (var k in o) e[k] = o[k];
  [true, false].forEach(function(cap){ L.forEach(function(h){ if (h[0] === t && h[2] === cap) h[1](e); }); });
  return e;
}
var W = {addEventListener: noop};
"""


def _run_off(parts, body):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — 끔 키 검사를 건너뛴다")
    js = _DOC + "".join("(new Function('window', 'document', %s))(W, document);\n" % json.dumps(p) for p in parts) + body
    p = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=30)   # 키 표가 커서 -e 인자 한도(128KB)를 넘는다
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_off_keeps_ctrl_k_and_shift_shift():
    """판단 28 — 키 자산 없이 셸 번들만으로 Ctrl+K 가 검색 창 「동작」을, Shift 두 번이 검색 창을 연다."""
    want = (ui.SEARCH_JS, ui.KBDBASE_JS, ui.PALETTE_JS)
    parts = [p for p in ui.SHELL_JS_PARTS if p in want]
    body = ("var calls = []; W._sw = {isOpen: function(){ return false; }, tab: function(){ return ''; },"
            " open: function(t){ calls.push(t || 'open'); }, close: noop, toggleInc: noop};"
            "fire('keydown', {key: 'Shift', code: 'ShiftLeft', shiftKey: true}); fire('keyup', {key: 'Shift', code: 'ShiftLeft'});"
            "fire('keydown', {key: 'Shift', code: 'ShiftLeft', shiftKey: true}); fire('keyup', {key: 'Shift', code: 'ShiftLeft'});"
            "var k = fire('keydown', {key: 'k', code: 'KeyK', ctrlKey: true});"
            "console.log(JSON.stringify({calls: calls, prevented: k.defaultPrevented}));")
    got = _run_prop(parts, body)                     # Shift 두 번은 window 잡기 단계에서 듣는다(#20257)
    assert got == {"calls": ["open", "act"], "prevented": True}
    # 끔 화면에 실제로 실리는 것이 이 조각들이다 — 키 자산은 없다
    from helpers import inline_assets
    ui.set_hotkeys(ui.HOTKEY_DEFAULTS, False)
    try:
        html = inline_assets(ui.page("t", "<p>b</p>"))
        assert "window._hk" not in html and all(p in html for p in want)
    finally:
        ui.set_hotkeys(ui.HOTKEY_DEFAULTS, True)


def test_off_keeps_row_menu_arrows():
    """판단 28 — 행 메뉴 안 ↓·↑ 는 행 목록이 늘 싣는 rowmenu.js 가 받는다(키 자산과 무관)."""
    import made_view
    ui.set_hotkeys(ui.HOTKEY_DEFAULTS, False)
    try:
        assert f"<script>{ui.ROWMENU_JS}</script>" in made_view.render_page({"view": ["made"]})
    finally:
        ui.set_hotkeys(ui.HOTKEY_DEFAULTS, True)
    body = ("function it(n){ return {n: n, tagName: 'BUTTON', disabled: false, closest: function(){ return null; },"
            " focus: function(){ document.activeElement = this; }}; }"
            "var a = it('a'), b = it('b'), s = it('s');"
            "var d = {querySelector: function(q){ return q === 'summary' ? s : null; },"
            " querySelectorAll: function(){ return [a, b]; }, contains: function(x){ return x === a || x === b; }};"
            "document.querySelector = function(q){ return q === 'details.rowmenu[open]' ? d : null; };"
            "document.activeElement = a;"
            "var e1 = fire('keydown', {key: 'ArrowDown'}); var at1 = document.activeElement.n;"
            "fire('keydown', {key: 'ArrowUp'}); var at2 = document.activeElement.n;"
            "console.log(JSON.stringify([at1, at2, e1.defaultPrevented]));")
    assert _run_off([ui.ROWMENU_JS], body) == ["b", "a", True]


# 키 자산의 keydown 듣개를 대역 문서 위에서 돌린다(#2345 리뷰) — 결정 행 하나(포커스가 그 안)와 그 행의 세 단추(선택지 2·「제안대로 답」
# form.def·되돌림 form.rev). 시계(setTimeout·setInterval)는 대역이라 기다리지 않는다 — 유예는 「아직 안 보냈다」로만 잰다.
_KEYDOC = """
var noop = function(){}, L = [], sent = [], made = [], Q = [];
setTimeout = function(f){ Q.push(f); return Q.length; }; clearTimeout = noop;
setInterval = function(f){ Q.push(f); return Q.length; }; clearInterval = noop;
function CL(){ var s = {}; return {add: function(c){ s[c] = 1; }, remove: function(c){ delete s[c]; },
  contains: function(c){ return !!s[c]; }}; }
var body = {classList: CL(), tagName: 'BODY', closest: function(){ return null; }, matches: function(){ return false; },
  appendChild: function(x){ made.push(x); return x; }};
var document = {documentElement: {classList: CL()}, body: body, activeElement: body, visibilityState: 'visible',
  addEventListener: function(t, f, c){ L.push([t, f, !!c]); },
  querySelector: function(){ return null; }, querySelectorAll: function(){ return []; },
  contains: function(){ return true; },
  createElement: function(t){ return {tagName: t.toUpperCase(), className: '', hidden: false, innerHTML: '',
    setAttribute: noop, appendChild: noop}; }};
var W = {addEventListener: noop};
var location = {hash: '', pathname: '/decisions', search: ''};
function btn(name, value, cls, text){
  var f = {className: cls, getAttribute: function(k){ return k === 'data-src' ? f.src || null
             : '/decisions/1/' + (cls === 'rev' ? 'reopen' : 'answer'); },
           querySelector: function(q){ return q === 'button[type=submit]' ? b : null; },
           requestSubmit: function(){ sent.push(cls + ':' + (name || '-') + ':' + (value || '-')); }};
  var b = {name: name, value: value, form: f, disabled: false, textContent: text, closest: function(){ return null; }};
  return b;
}
var OPT2 = btn('opt', '2', 'ch', '2) 나'), DEF = btn('', '', 'def', '제안대로 답'), REV = btn('', '', 'rev', '되돌림');
var ROW = {classList: CL(), tagName: 'DIV', contains: function(a){ return a === ROW; }, closest: function(){ return null; },
  matches: function(){ return false; }, querySelector: function(){ return null; },
  querySelectorAll: function(s){ return s.indexOf('form.def') === 0 ? [DEF] : s.indexOf('form.rev') === 0 ? [REV]
    : s.indexOf('button[name=opt][value="2"]') === 0 ? [OPT2] : []; }};
document.activeElement = ROW;
(new Function('window', 'document', %s))(W, document);
var RS = [{row: ROW, link: ROW}];
W._kb0.rows = function(){ return RS; };
W._kb0.shown = function(){ return true; };
L.length = 0;
(new Function('window', 'document', 'location', %s))(W, document, location);
function key(k, code){
  var e = {type: 'keydown', key: k, code: code, target: document.activeElement, defaultPrevented: false, repeat: false,
           preventDefault: function(){ this.defaultPrevented = true; }, stopPropagation: noop};
  L.forEach(function(h){ if (h[0] === 'keydown') h[1](e); });
  return e;
}
function line(){ var l = made.filter(function(x){ return x.className === 'hkline'; })[0]; return l && !l.hidden ? l.innerHTML : ''; }
"""


def _run_keys(body):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — 키 듣개 검사를 건너뛴다")
    js = _KEYDOC % (json.dumps(ui.KBDBASE_JS), json.dumps(ui.KEYS_JS)) + body
    p = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=30)   # 키 표가 커서 -e 인자 한도(128KB)를 넘는다
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_d_and_u_submit_at_once_numbers_wait():
    """판단 32 — 기본값이 있는 결정의 `d`(제안대로 답)와 `u`(되돌림)는 이 판 전처럼 누르는 즉시 보내고, 숫자는 상태 줄에 10초를
    세며 보내지 않는다(Enter 가 지금 보낸다)."""
    r = _run_keys("""
var out = {};
key('d', 'KeyD'); out.d = sent.slice(); out.dLine = line();
sent = []; key('u', 'KeyU'); out.u = sent.slice();
sent = []; key('2', 'Digit2'); out.two = sent.slice(); out.twoLine = line();
key('Enter', 'Enter'); out.enter = sent.slice();
console.log(JSON.stringify(out));
""")
    assert r["d"] == ["def:-:-"] and r["dLine"] == ""
    assert r["u"] == ["rev:-:-"]
    assert r["two"] == [] and "2번 「나」로 답한다" in r["twoLine"] and "<b>10</b>초 뒤 보낸다" in r["twoLine"]
    assert r["enter"] == ["ch:opt:2"]


def test_d_waits_for_recommendation_only():
    """이슈 #20056 판단 33 — 기본값이 없고 글 권장만 있는 결정(`data-src="rec"`)의 `d` 는 숫자 키처럼 10초를 기다린다. Esc 는
    되돌리고 Enter 는 지금 보낸다."""
    r = _run_keys("""
var out = {};
DEF.form.src = 'rec';
key('d', 'KeyD'); out.d = sent.slice(); out.line = line();
key('Escape', 'Escape'); out.esc = sent.slice(); out.undo = line();
key('d', 'KeyD'); key('Enter', 'Enter'); out.enter = sent.slice();
console.log(JSON.stringify(out));
""")
    assert r["d"] == [] and "<b>10</b>초 뒤 보낸다" in r["line"]
    assert r["esc"] == [] and "답을 되돌렸다" in r["undo"]
    assert r["enter"] == ["def:-:-"]


def test_esc_closes_pending_g_before_grace():
    """#780 「가장 위에 뜬 것 하나만 닫는다」 — 숫자 답 유예 중 `g` 를 눌러 글자 표(g 대기)가 떠 있으면 첫 Esc 는 그것만 닫고 유예는
    그대로 센다. 두 번째 Esc 가 유예를 되돌린다."""
    r = _run_keys("""
var out = {};
key('2', 'Digit2'); key('g', 'KeyG'); out.armed = body.classList.contains('hk-g');
key('Escape', 'Escape'); out.g1 = body.classList.contains('hk-g'); out.line1 = line();
key('Escape', 'Escape'); out.line2 = line(); out.sent = sent.slice();
console.log(JSON.stringify(out));
""")
    assert r["armed"] is True
    assert r["g1"] is False and "초 뒤 보낸다" in r["line1"]           # 첫 Esc — g 만 닫혔고 유예는 산다
    assert "답을 되돌렸다" in r["line2"] and r["sent"] == []           # 둘째 Esc — 유예를 되돌렸다


def test_alt_arrows_on_a_pinned_issue_row_move_it_inside_the_pin_box():
    """이슈 #20361 작업 8 — 고정 행 안에 포커스를 두고 Alt+↑/↓ 는 `window._pinsort.move(행, up|down)`, Alt+Shift+↑/↓ 는 `top|bottom`. 순서 컨테이너
    행(`[data-reorder] .row[data-rid]`)이면 예전 그대로 `_reorder.move` 만 부른다. 고정 행도 순서 행도 아니면 아무 일 없고 키도 안 먹는다."""
    got = _run_keys("""
var calls = [], PIN = {tag: 'pin'}, RW = {tag: 'rw'};
W._pinsort = {move: function(r, d){ calls.push(['pin', r.tag, d]); }};
W._reorder = {move: function(r, d){ calls.push(['reorder', r.tag, d]); }};
function alt(k, shift){
  var e = {type: 'keydown', key: k, code: k, altKey: true, shiftKey: !!shift, target: document.activeElement, defaultPrevented: false, repeat: false,
           preventDefault: function(){ this.defaultPrevented = true; }, stopPropagation: noop};
  L.forEach(function(h){ if (h[0] === 'keydown') h[1](e); });
  return e.defaultPrevented;
}
function focusIn(sel, hit){ ROW.closest = function(s){ return s === sel ? hit : null; }; }
var out = {};
focusIn('[data-pinsort] [data-pin-iid]', PIN);
out.down = alt('ArrowDown'); out.up = alt('ArrowUp'); out.top = alt('ArrowUp', true); out.bottom = alt('ArrowDown', true);
focusIn('[data-reorder] .row[data-rid]', RW);
out.reorder = alt('ArrowDown', true);
focusIn('x', null);
out.none = alt('ArrowDown');
out.calls = calls;
console.log(JSON.stringify(out));
""")
    assert got["calls"] == [["pin", "pin", "down"], ["pin", "pin", "up"], ["pin", "pin", "top"], ["pin", "pin", "bottom"], ["reorder", "rw", "bottom"]]
    assert [got[k] for k in ("down", "up", "top", "bottom", "reorder", "none")] == [True, True, True, True, True, False]


def test_key_name_drops_count_badges():
    """레일 칸 이름은 보이는 글에서 아이콘·글쇠·개수(메뉴 숫자 `.mcnt`, `.badge`)를 뺀 것 — 「결정 12」가 아니라 「결정」."""
    got = _run_keys("""
function kid(cls, t){ return {cls: cls, t: t}; }
function fakeEl(kids){
  var el = {nodeType: 1, getAttribute: function(){ return null; }, matches: function(){ return false; },
    cloneNode: function(){
      var ks = kids.map(function(k){ return {cls: k.cls, t: k.t}; });
      var c = {querySelectorAll: function(sel){
        return ks.filter(function(k){ return !k.gone && sel.split(',').some(function(s){
          s = s.trim(); return s === 'kbd' ? k.cls === 'kbd' : s.charAt(0) === '.' && (' ' + k.cls + ' ').indexOf(' ' + s.slice(1) + ' ') >= 0;
        }); }).map(function(k){ return {remove: function(){ k.gone = true; }}; }); }};
      Object.defineProperty(c, 'textContent', {get: function(){
        return ks.filter(function(k){ return !k.gone; }).map(function(k){ return k.t; }).join(' '); }});
      return c; }};
  return el;
}
var N = W._keyActs.keyName;
console.log(JSON.stringify([N(fakeEl([kid('msr', 'gavel'), kid('lb', '결정'), kid('badge mcnt', '12')]), false),
  N(fakeEl([kid('lb', '알림'), kid('badge', '3')]), true),
  N(Object.assign(fakeEl([kid('lb', '사람이 쓴 글')]), {getAttribute: function(k){ return k === 'data-keyname' ? '답 펴고 접기' : null; }}), true)]));
""")
    assert got == ["결정", "알림", "답 펴고 접기"]      # 보이는 글이 사람의 글인 단추는 `data-keyname` 이 이름이다(#20883)


def test_end_lands_like_j_to_the_end():
    """판단 9 — End 는 j 를 끝까지 누른 것과 같은 자리에 선다(#2369). 접이 손잡이(「나머지 N건」, data-key 가 fold-…)는 j/k 가 걷는
    항목이지만 패널이 없어 고른 행(.sel)이 따라가지 않는다 — j 로 끝까지 가면 마지막 이슈 행을 거쳐 손잡이에 닿으므로 .sel 은 그 행에
    남는다. End 도 마지막 이슈 행을 거쳐(flow.js 가 그 포커스로 .sel 을 단다) 손잡이에 닿아야 한다 — 바로 뛰면 .sel 이 출발 행에 남는다.
    끝 항목이 이슈 행이면 거칠 것 없이 한 번에 간다."""
    r = _run_keys("""
var seen = [];
function R(k){ var r = {k: k, classList: CL(), tagName: 'DIV', closest: function(){ return null; }, matches: function(){ return false; },
  getAttribute: function(n){ return n === 'data-key' ? k : null; }, hasAttribute: function(){ return true; },
  setAttribute: noop, scrollIntoView: noop, querySelector: function(){ return null; }, querySelectorAll: function(){ return []; },
  contains: function(a){ return a === r; }, focus: function(){ seen.push(k); document.activeElement = r; }}; return r; }
function list(ks){ RS = ks.map(function(k){ var r = R(k); return {row: r, link: r}; }); document.activeElement = RS[0].row; seen = []; }
var out = {};
list(['issue-1', 'issue-2', 'issue-3', 'fold-wf-wait']);
key('j', 'KeyJ'); key('j', 'KeyJ'); key('j', 'KeyJ'); out.j = seen.slice();
list(['issue-1', 'issue-2', 'issue-3', 'fold-wf-wait']);
var e = key('End', 'End'); out.end = seen.slice(); out.prevented = e.defaultPrevented;
list(['issue-1', 'issue-2', 'issue-3']);
key('End', 'End'); out.plain = seen.slice();
list(['issue-1', 'fold-wf-wait']); document.activeElement = RS[1].row;
key('End', 'End'); out.again = seen.slice();
console.log(JSON.stringify(out));
""")
    assert r["j"] == ["issue-2", "issue-3", "fold-wf-wait"]
    assert r["end"] == r["j"][-2:] and r["prevented"] is True     # 마지막 이슈 행을 거쳐 손잡이로 — .sel 이 j 와 같은 행에
    assert r["plain"] == ["issue-3"]
    assert r["again"] == ["fold-wf-wait"]                          # 손잡이에서 다시 End — j 처럼 .sel 을 옮기지 않는다


_S_KEY = """
var noop = function(){}, el = {classList: {add: noop, remove: noop, contains: function(){ return false; }}};
var document = {documentElement: el, querySelectorAll: function(){ return []; }}, location = {hash: '', pathname: '/', search: ''};
var H = {}, hit = [], tog = 0, body = {tagName: 'BODY', closest: function(){ return null; }, classList: el.classList};
document.addEventListener = function(t, f){ (H[t] = H[t] || []).push(f); };
document.body = body;
var links = {s: {href: '/assist', getAttribute: function(){ return null; }}};
document.querySelector = function(q){ var m = /^a\\.ditem\\[data-hk="(.)"\\]$/.exec(q); return m && links[m[1]] || null; };
var W = {addEventListener: noop, top: %s};
location.href = '/issues'; location.origin = 'x';
(new Function('window', 'document', %s))(W, document);
(new Function('window', 'document', 'location', 'URL', 'setTimeout', 'clearTimeout', %s))(
  W, document, location, function(){ this.origin = 'x'; this.pathname = '/assist'; }, function(){ return 1; }, noop);
function key(c, o){
  var e = {key: c, code: 'Key' + c.toUpperCase(), target: body, stop: 0, preventDefault: function(){ this.defaultPrevented = true; }};
  for (var k in o || {}) e[k] = o[k];
  H.keydown.forEach(function(f){ f(e); });
  return !!e.defaultPrevented;
}
"""
_SHELL = "{wdDesk: {bar: {toggle: function(){ tog++; }}}}"


def _s(top, body):
    """`W.top` 이 `top` 인 창에 키 자산을 올리고 `key(글쇠)` 로 친다."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — 키 s 검사를 건너뛴다")
    p = subprocess.run([node, "-"], input=_S_KEY % (top, json.dumps(ui.KBDBASE_JS), json.dumps(ui.KEYS_JS)) + body,
                       capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_s_opens_the_shell_statusbar_once_per_press():
    """`s` 는 셸의 표시줄을 여닫는다(#20109). 누르고 있는 반복, Ctrl+S, 입력칸의 s 는 아니고, 한글 자판은 물리 자리로 읽는다."""
    edit = "{target: {tagName: 'INPUT', type: 'text', closest: function(){ return this; }}}"
    assert _s(_SHELL, "var r = [key('s'), tog, key('s', {repeat: true}), tog, key('s', {ctrlKey: true}), tog, key('s', %s), tog,"
                      " key('ㄴ', {code: 'KeyS'}), tog]; console.log(JSON.stringify(r));" % edit) == [
        True, 1, False, 1, False, 1, False, 1, True, 2]


def test_g_s_still_goes_to_its_screen():
    assert _s(_SHELL, "key('g'); key('s'); console.log(JSON.stringify([tog, location.href]));") == [0, "/assist"]


@pytest.mark.parametrize("top", ["null", "{}", "Object.defineProperty({}, 'wdDesk', {get: function(){ throw new Error('다른 출처'); }})"])
def test_s_does_nothing_without_a_shell(top):
    """폰과 브라우저 탭 — 키를 막지 않고 흘린다. `?` 겹침에도 줄이 안 선다."""
    assert _s(top, "var q = W._keyActs.pure; console.log(JSON.stringify([key('s'), tog, q.whenOk('bar')]));") == [False, 0, False]
    assert _s(_SHELL, "console.log(JSON.stringify(W._keyActs.pure.whenOk('bar')));") is True


def test_g_letter_to_the_secretary_goes_through_its_press_rule():
    """`g 9` 처럼 `/secretary` 로 가는 글자는 조수 누름 규칙(web/secretary.js `wdSec.claim`)이 받는다 — 받으면 주소로 안 간다.
    다른 화면은 그대로 간다(`claim` 이 거절한다). 조수 스크립트가 없는 창도 그대로 간다."""
    body = """links['9'] = {href: '/secretary', getAttribute: function(){ return null; }};
var claimed = [];
W.wdSec = {claim: function(h){ claimed.push(h); return h === '/secretary'; }};
key('g'); key('9', {code: 'Digit9'}); var a = location.href;
key('g'); key('s'); var b = location.href;
delete W.wdSec; location.href = '/issues'; key('g'); key('9', {code: 'Digit9'});
console.log(JSON.stringify([a, b, claimed, location.href]));"""
    assert _s("null", body) == ["/issues", "/assist", ["/secretary", "/assist"], "/secretary"]


_HIDE_TABLE = {
    "groups": ["어디서나", "화면 꼴"],
    "rows": [
        {"k": ["p"], "or": [], "g": "어디서나", "d": "화면 보내기", "w": "", "at": ""},
        {"k": ["s"], "or": [], "g": "그 밖", "d": "상태 표시줄", "w": "bar", "at": ""},
        {"k": ["n"], "or": [], "g": "어디서나", "d": "새 이슈", "w": "", "at": ""},
        {"k": ["p"], "or": [], "g": "화면 꼴", "d": "Push", "w": "#gb-root", "at": "Git 작업대", "h": ["p"]},
    ],
    "folds": [{"t": "코드 화면에서만",
               "rows": [{"k": ["n"], "or": [], "g": "", "d": "찾은 줄", "w": ".code", "at": "", "h": ["n"]}]}],
}


def _hide_groups(q, present=()):
    return _run("""
W._WDKEYS = %s; var HAVE = %s;
document.querySelector = function(s){ return HAVE.indexOf(s) >= 0 ? {} : null; };
console.log(JSON.stringify(P.helpGroups(%s)));
""" % (json.dumps(_HIDE_TABLE, ensure_ascii=False), json.dumps(list(present)), json.dumps(q)))


def test_help_groups_drop_hidden_everywhere_rows():
    """키 표 hides(이슈 #20292, 결정 20292.1) — 화면 줄이 가린 「어디서나」 글자의 줄은 그 화면 `?` 에서 빠진다. Git 작업대에서 `?` 를
    누르면 「p 화면 보내기」 대신 「p Push」만 선다. 거르기로 찾아도 가려진 줄은 안 나온다. 접이 줄의 가림도 그 화면에서 먹는다."""
    def ds(g):
        return [r["d"] for x in g for r in x["rows"]]
    assert "화면 보내기" in ds(_hide_groups(""))                       # 그 화면이 아니면 그대로
    on = _hide_groups("", present=("#gb-root",))
    assert "화면 보내기" not in ds(on) and "Push" in ds(on) and "새 이슈" in ds(on)
    assert "화면 보내기" not in ds(_hide_groups("보내기", present=("#gb-root",)))
    code = _hide_groups("", present=(".code",))
    assert "새 이슈" not in ds(code) and "화면 보내기" in ds(code)


def test_hidden_letter_takes_only_its_shift_pair():
    """화면이 `n` 을 가리면 Shift+N 줄도 빠지지만, 그 화면이 안 먹는 Ctrl+N·Ctrl+Shift+N·Ctrl+Alt+Shift+N 줄은 남는다(이슈 #20544)."""
    def row(d, *k, **kw):
        return {"k": list(k), "or": [], "g": "어디서나", "d": d, "w": "", "at": "", **kw}
    table = {"groups": ["어디서나"], "folds": [], "rows": [
        row("새 이슈", "n"), row("새 대화", "Shift", "N"), row("클래스", "Ctrl", "N"), row("파일", "Ctrl", "Shift", "N"), row("이름", "Ctrl", "Alt", "Shift", "N"),
        {"k": ["n"], "or": [], "g": "어디서나 아님", "d": "연결 추가", "w": ".db", "at": "", "h": ["n"]}]}
    got = _run("""
W._WDKEYS = %s; document.querySelector = function(s){ return s === '.db' ? {} : null; };
console.log(JSON.stringify(P.helpGroups('')));
""" % json.dumps(table, ensure_ascii=False))
    assert [r["d"] for g in got for r in g["rows"]] == ["클래스", "파일", "이름"]


def test_learning_hint_is_lifted_off_the_composer():
    """익히기 알림이 글 칸 폼을 덮으면 그 위로 올린다 — 안 덮거나(다른 열) 올릴 자리가 없으면 CSS 자리 그대로다(이슈 #20544)."""
    got = _run("""
var b = {left: 16, right: 280, top: 742, bottom: 784}, f = {left: 0, right: 390, top: 700, bottom: 800};
console.log(JSON.stringify([P.promoLift(b, [f], 800), P.promoLift(b, [{left: 400, right: 900, top: 700, bottom: 800}], 800), P.promoLift(b, [], 800),
  P.promoLift(b, [{left: 0, right: 390, top: 20, bottom: 800}], 800)]));
""")
    assert got == [108, 0, 0, 0]


@pytest.mark.parametrize("solo,head", [("false", "그 밖"), ("true", "화면 꼴")])
def test_status_bar_row_leaves_the_pane_group_in_single_screen(solo, head):
    """「한 화면씩」 창에도 상태 표시줄이 서서 `s` 줄이 선다(이슈 #20485 4-4). 칸도 묶음도 없는 창이라 「칸과 묶음 — 그 밖」이 아니라
    「화면 꼴」에 세운다. 탭 줄 창은 표 그대로다."""
    table = {"groups": ["화면 꼴", "그 밖"], "folds": [],
             "rows": [{"k": ["s"], "or": [], "g": "그 밖", "d": "상태 표시줄", "w": "bar", "at": ""}]}
    got = _run("""
W._WDKEYS = %s; W.top = {wdDesk: {solo: %s, bar: {}}};
document.querySelector = function(){ return null; };
console.log(JSON.stringify(P.helpGroups('')));
""" % (json.dumps(table, ensure_ascii=False), solo))
    assert [(g["g"], [r["d"] for r in g["rows"]]) for g in got] == [(head, ["상태 표시줄"])]


# 겹친 층 Esc·닫은 뒤 포커스(이슈 #20292, docs/dev-standards.md 1절) — 열린 층이 부르는 `_kb0.takeEsc`·`_kb0.giveBack`.
# 키 바탕만 대역 문서 위에 올리고 가짜 이벤트·가짜 요소로 잰다(DOM 없이). 짓는 쪽 그물은 tests/test_layer_esc.py.
_KB0 = """
var noop = function(){};
var body = {tagName: 'BODY'};
var document = {documentElement: {}, body: body, activeElement: body, addEventListener: noop,
  querySelector: function(){ return null; }, querySelectorAll: function(){ return []; }};
var W = {addEventListener: noop};
globalThis.getComputedStyle = function(x){ return {visibility: x.hid ? 'hidden' : 'visible'}; };
(new Function('window', 'document', %s))(W, document);
var K = W._kb0;
function ev(o){ var e = {key: 'Escape', defaultPrevented: false, preventDefault: function(){ this.defaultPrevented = true; }};
  for (var k in o) e[k] = o[k]; return e; }
function node(name, o){ var n = {name: name, isConnected: true, offsetParent: {}, kids: [],
  getClientRects: function(){ return this.offsetParent ? [{}] : []; },
  contains: function(x){ return x === this || this.kids.indexOf(x) >= 0; },
  focus: function(){ document.activeElement = this; }};
  for (var k in o) n[k] = o[k]; return n; }
"""


def _kb0(body):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — 겹친 층 Esc 검사를 건너뛴다")
    js = _KB0 % json.dumps(ui.KBDBASE_JS) + body
    p = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=30)   # 키 표가 커서 -e 인자 한도(128KB)를 넘는다
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_take_esc_one_layer_at_a_time():
    """앞 층이 받은 Esc(defaultPrevented)는 비키고, 받으면 막아 다음 층이 비키게 한다. Esc 가 아니거나 한글 조합 중이면 안 받는다."""
    got = _kb0("var a = ev({}), first = K.takeEsc(a), second = K.takeEsc(a);"
               "console.log(JSON.stringify([first, a.defaultPrevented, second,"
               " K.takeEsc(ev({key: 'Enter'})), K.takeEsc(ev({isComposing: true})), K.takeEsc(ev({keyCode: 229})),"
               " K.takeEsc(ev({defaultPrevented: true}))]));")
    assert got == [True, True, False, False, False, False, False]


def test_give_back_returns_focus_to_opener():
    """닫은 층 안이나 body 에 포커스가 떨어졌으면 연 자리로. 연 자리가 빠졌거나 안 보이면 대신 갈 자리로. 포커스가 이미 다른 데
    있으면 손대지 않는다."""
    got = _kb0("var layer = node('layer'), inner = node('inner'), op = node('opener'), fb = node('fallback'), other = node('other');"
               "layer.kids.push(inner); var out = [];"
               # body 에 떨어짐 → 연 자리
               "document.activeElement = body; out.push(K.giveBack(layer, op, fb), document.activeElement.name);"
               # 층 안에 남음 → 연 자리
               "document.activeElement = inner; out.push(K.giveBack(layer, op, fb), document.activeElement.name);"
               # 연 자리가 문서에서 빠짐 → 대신 갈 자리
               "document.activeElement = body; op.isConnected = false; out.push(K.giveBack(layer, op, fb), document.activeElement.name);"
               # 연 자리가 안 그려짐(상자 없음) → 대신 갈 자리
               "document.activeElement = body; op.isConnected = true; op.offsetParent = null;"
               " out.push(K.giveBack(layer, op, fb), document.activeElement.name);"
               # 떠 있는 단추(position:fixed — offsetParent 는 null 이지만 상자가 있다) → 연 자리
               "document.activeElement = body; op.getClientRects = function(){ return [{}]; };"
               " out.push(K.giveBack(layer, op, fb), document.activeElement.name);"
               # 포커스가 이미 층 밖 다른 자리 → 그대로
               "op.offsetParent = {}; document.activeElement = other; out.push(K.giveBack(layer, op, fb), document.activeElement.name);"
               # 갈 자리가 없다 → 그대로
               "document.activeElement = body; out.push(K.giveBack(layer, null, null), document.activeElement === body);"
               "console.log(JSON.stringify(out));")
    assert got == [True, "opener", True, "opener", True, "fallback", True, "fallback", True, "opener", False, "other",
                   False, True]


def test_give_back_skips_hidden_and_reports_a_failed_focus():
    """브라우저 확인(#20292 2회): 닫힌 FAB 메뉴의 단추는 상자가 있어도 visibility:hidden 이라 focus() 가 조용히 실패한다 —
    연 자리든 대신 갈 자리든 숨었으면 건너뛰고, 옮겨지지 않았으면 false 다."""
    got = _kb0("var layer = node('layer'), op = node('opener'), fb = node('fallback'), out = [];"
               # 연 자리가 숨음 → 대신 갈 자리
               "document.activeElement = body; op.hid = true; out.push(K.giveBack(layer, op, fb), document.activeElement.name);"
               # 둘 다 숨음 → 그대로 body, false
               "document.activeElement = body; fb.hid = true; out.push(K.giveBack(layer, op, fb), document.activeElement === body);"
               # focus() 가 안 먹는 자리 → false
               "document.activeElement = body; op.hid = false; op.focus = function(){}; out.push(K.giveBack(layer, op, fb),"
               " document.activeElement === body);"
               "console.log(JSON.stringify(out));")
    assert got == [True, "fallback", False, True, False, True]


def test_f_opens_the_talk_find_panel_when_no_filter_field_is_shown():
    """이슈 #20301 판단 15 — `f` 는 보이는 거르기 칸이 있으면 그 칸이 먼저(`focusFind`), 없으면 대화 면의 찾기 판을 연다
    (`#sessionchat` 의 `tkFind.open`). 대화 면이 아니면 아무 일 없다."""
    r = _run_keys("""
var opened = [], talk = {tkFind: {open: function(o){ opened.push(o); }}}, here = talk;
document.getElementById = function(id){ return id === 'sessionchat' ? here : null; };
var e1 = key('f', 'KeyF');
var out = {first: [opened.slice(), e1.defaultPrevented]};
here = null; opened = [];
key('f', 'KeyF'); out.none = opened.length;
var fld = {offsetParent: 1, getClientRects: function(){ return [1]; }, focus: function(){ out.focused = true; }, select: noop,
           closest: function(){ return null; }, matches: function(){ return false; }};
here = talk; document.querySelectorAll = function(s){ return s.indexOf('[data-wd-filter]') === 0 ? [fld] : []; };
key('f', 'KeyF'); out.filter = [opened.length, !!out.focused];
console.log(JSON.stringify(out));
""")
    assert r["first"] == [[None], True] and r["none"] == 0
    assert r["filter"][1] is True and r["filter"][0] == 0


def test_f_unfolds_a_folded_filter_field_before_focusing_it():
    """이슈 #20619 — 폰에서 접힌 필터 칸은 안 보이므로 `focusFind` 가 `window._wfUnfold` 로 편 뒤에 초점을 준다."""
    r = _run_keys("""
var out = {};
var fld = {offsetParent: null, focus: function(){ out.focused = true; }, select: noop,
           closest: function(){ return null; }, matches: function(){ return false; }};
W._wfUnfold = function(t){ if (t === fld) fld.offsetParent = 1; };
document.getElementById = function(){ return null; };
document.querySelectorAll = function(s){ return s.indexOf('[data-wd-filter]') === 0 ? [fld] : []; };
var e = key('f', 'KeyF');
out.done = e.defaultPrevented;
console.log(JSON.stringify(out));
""")
    assert r == {"focused": True, "done": True}


# 이슈 #20257 — 화면이 window 잡기 단계에서 다른 글쇠를 삼켜도(stopPropagation) Shift 두 번 판정은 그 글쇠를 본다.
# 대역은 브라우저 전파 순서(window 잡기 → document 잡기 → document 거품 → window 거품)와 stopPropagation 을 흉내 낸다 —
# 같은 자리(currentTarget)의 다른 듣개는 stopPropagation 뒤에도 돈다(stopImmediatePropagation 만 막는다).
_PROPDOC = """
var noop = function(){};
var body = {closest: function(){ return null; }, matches: function(){ return false; }, tagName: 'BODY'};
function T(){ var l = []; return {l: l, addEventListener: function(t, f, c){ l.push([t, f, !!c]); }}; }
var Wt = T(), Dt = T();
var document = {documentElement: {classList: {add: noop}}, body: body, activeElement: body,
  addEventListener: Dt.addEventListener, querySelector: function(){ return null; }, querySelectorAll: function(){ return []; }};
var W = {addEventListener: Wt.addEventListener};
function fire(t, o){
  var stop = false, e = {type: t, target: document.activeElement, defaultPrevented: false, repeat: false,
    preventDefault: function(){ this.defaultPrevented = true; }, stopPropagation: function(){ stop = true; }};
  for (var k in o) e[k] = o[k];
  [[Wt, true], [Dt, true], [Dt, false], [Wt, false]].some(function(p){
    p[0].l.forEach(function(h){ if (h[0] === t && h[2] === p[1]) h[1](e); });
    return stop;
  });
  return e;
}
"""


def _run_prop(parts, body):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — Shift 두 번 전파 검사를 건너뛴다")
    js = _PROPDOC + "".join("(new Function('window', 'document', %s))(W, document);\n" % json.dumps(p) for p in parts) + body
    p = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_shift_shift_sees_keys_swallowed_at_window_capture():
    """#20257 — Git 화면 행 메뉴는 window 잡기 단계에서 F10·Tab 을 stopPropagation 한다(gitbench.js onKey). 판정이 그 뒤
    자리(document)에서 들으면 다른 글쇠를 못 봐 Shift+F10 → Shift+Tab 이 「Shift 두 번」이 되어 검색 창이 열렸다.
    Shift 를 홀로 두 번 누르면 지금처럼 연다. Shift 를 누른 채 마우스를 누른 것도 수정키로 쓴 것이다(이슈 #20744 — 「아이디어」에서
    사이까지 고르기를 잇달아 하면 검색 창이 떴다)."""
    want = (ui.SEARCH_JS, ui.KBDBASE_JS)
    parts = [p for p in ui.SHELL_JS_PARTS if p in want]
    body = """
var calls = []; W._sw = {isOpen: function(){ return false; }, open: function(){ calls.push('open'); }, toggleInc: noop};
W.addEventListener('keydown', function(e){                     // 셸 번들 뒤에 실리는 화면 듣개(gitbench.js onKey 꼴)
  if ((e.key === 'F10' && e.shiftKey) || e.key === 'Tab'){ e.preventDefault(); e.stopPropagation(); }
}, true);
function combo(k){ fire('keydown', {key: 'Shift', code: 'ShiftLeft', shiftKey: true});
  fire('keydown', {key: k, code: k, shiftKey: true}); fire('keyup', {key: k, code: k, shiftKey: true});
  fire('keyup', {key: 'Shift', code: 'ShiftLeft'}); }
function alone(){ fire('keydown', {key: 'Shift', code: 'ShiftLeft', shiftKey: true}); fire('keyup', {key: 'Shift', code: 'ShiftLeft'}); }
combo('F10'); combo('Tab'); var afterCombo = calls.slice();
combo('Tab'); alone(); var comboThenAlone = calls.slice();
alone(); alone(); var twoAlone = calls.slice();
function click(){ fire('keydown', {key: 'Shift', code: 'ShiftLeft', shiftKey: true}); fire('pointerdown', {shiftKey: true}); fire('keyup', {key: 'Shift', code: 'ShiftLeft'}); }
calls = []; click(); click(); var twoClicks = calls.slice();
console.log(JSON.stringify({afterCombo: afterCombo, comboThenAlone: comboThenAlone, twoAlone: twoAlone, twoClicks: twoClicks}));
"""
    got = _run_prop(parts, body)
    assert got == {"afterCombo": [], "comboThenAlone": [], "twoAlone": ["open"], "twoClicks": []}


def _escape_run(link_can_focus, pane_open=False):
    """`escape()` 본문만 떼어 작은 대역 위에서 돌린다 — 포커스가 행 안 다른 곳(a.wf-go)에 있고, 행 자체가 대표 링크다."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — keys.js escape() 검사를 건너뛴다")
    src = ui.KEYS_JS
    body = src[src.index("function escape(){"):]
    body = body[:body.index("\n  }\n") + 4]
    js = """
var doc = {activeElement: {id: 'inner'}, querySelector: function(){ return null; }};
var focused = 0, CAN = %s;
var link = {matches: function(){ return false; }, focus: function(){ focused++; if (CAN) doc.activeElement = link; }};
var window = {wdIssueWin: %s};
var document = doc;
function zenOn(){ return false; }
function rowOf(){ return {row: link, link: link}; }
var SELF = '.self';
%s
console.log(JSON.stringify({ret: escape(), focused: focused, moved: doc.activeElement === link}));
""" % ("true" if link_can_focus else "false", "{isOpen: function(){ return true; }}" if pane_open else "null", body)
    p = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_escape_claims_esc_only_when_focus_really_moved():
    """이슈 #20445 — 행 자체가 대표 링크인데 tabindex 가 없어 focus() 가 조용히 실패하면 Esc 를 먹지 않는다(먹으면 이슈 창을 닫는
    아래 층이 Esc 를 못 받는다). 실제로 옮겨졌으면 지금처럼 먹는다."""
    stuck = _escape_run(False)
    assert stuck == {"ret": False, "focused": 1, "moved": False}
    moved = _escape_run(True)
    assert moved == {"ret": True, "focused": 1, "moved": True}
    # 이슈 창이 열려 있으면 초점이 옮겨질 수 있어도 먹지 않는다 — Esc 는 창 닫기 몫(두 번 누름으로 연 뒤 초점이 tabindex -1 행 곁 링크에 있는 꼴)
    assert _escape_run(True, pane_open=True) == {"ret": False, "focused": 0, "moved": False}


def test_hop_between_rows_chips_and_tabs():
    """이슈 #20485 1-1 — 첫 행 ↑ 는 보기 칩, 칩 ↑ 는 위 탭 줄, 탭 ↓ 는 칩, 칩 ↓ 는 첫 행. 한쪽이 없는 화면은 있는 쪽으로 가고, 갈 데가
    없으면 빈 글(키를 브라우저에 흘린다). 칩 줄이 둘인 화면의 거르기 칩(filter)은 보기 칩으로 올라간다."""
    full, no_chip, no_tab, none = ({"tab": 1, "chip": 1, "row": 1}, {"tab": 1, "row": 1}, {"chip": 1, "row": 1}, {})
    rows = [("row", "ArrowUp", full, "chip"), ("chip", "ArrowUp", full, "tab"), ("tab", "ArrowDown", full, "chip"), ("chip", "ArrowDown", full, "row"),
            ("filter", "ArrowUp", full, "chip"), ("filter", "ArrowDown", full, "row"), ("filter", "ArrowUp", no_chip, "tab"),
            ("row", "ArrowUp", no_chip, "tab"), ("tab", "ArrowDown", no_chip, "row"), ("row", "ArrowUp", no_tab, "chip"), ("chip", "ArrowUp", no_tab, ""),
            ("tab", "ArrowUp", full, ""), ("row", "ArrowUp", none, ""), ("chip", "ArrowDown", none, ""), ("row", "ArrowDown", full, "")]
    got = _run("console.log(JSON.stringify(%s.map(function(r){ return P.hop(r[0], r[1], r[2]); })));" % json.dumps(rows))
    assert got == [r[3] for r in rows]


def _y(body):
    """키 `y` — 머리의 「따로 열기」 링크(`a.toppop`)가 선 화면에서 친다. `A` 가 그 링크, `hit` 은 누른 수."""
    return _s("null", """
var A = {offsetParent: {}, click: function(){ hit.push('pop'); }}, T = null, Q0 = document.querySelector, dlg = null;
document.querySelector = function(q){ return q === 'a.toppop' ? A : q === 'a.tk-win' ? T : q === 'dialog[open]' ? dlg : Q0(q); };
""" + body)


def test_y_presses_the_popout_item_in_the_tools_menu():
    """이슈 #20821 — 이슈 화면은 「따로 열기」가 머리 단추가 아니라 도구줄 ⋯ 의 항목이다(이슈 #20762). `y` 는 접힌 메뉴 안의 그 항목을 누르고,
    ⋯ 가 안 보이거나(폰) 항목을 CSS 가 걷었으면 흘린다."""
    got = _y("""
A = null;
var S = {offsetParent: {}}, disp = 'flex', Q1 = document.querySelector;
var M = {click: function(){ hit.push('menu'); }, closest: function(){ return {querySelector: function(){ return S; }}; }};
document.querySelector = function(q){ return q === 'details.rowmenu a[data-popout]' ? M : Q1(q); };
global.getComputedStyle = function(){ return {display: disp}; };
var r = [key('y'), hit.join()];
S.offsetParent = null; r.push(key('y'), hit.length); S.offsetParent = {};
disp = 'none'; r.push(key('y'), hit.length); disp = 'flex';
dlg = {}; r.push(key('y'), hit.length);
console.log(JSON.stringify(r));
""")
    assert got == [True, "menu", False, 1, False, 1, False, 1]


def test_y_presses_the_popout_button():
    """이슈 #20485 1-3 — `y` 는 「따로 열기」를 누른 것과 같다. 누르고 있는 반복은 한 번만 열고, 단추가 없거나 안 보이거나(폰) 대화창이 덮으면
    막지 않고 흘린다. `g y` 는 여전히 단축키 화면이다."""
    got = _y("""
var r = [key('y'), hit.length, key('y', {repeat: true}), hit.length];
A.offsetParent = null; r.push(key('y'), hit.length); A.offsetParent = {};
dlg = {}; r.push(key('y'), hit.length); dlg = null;
links.y = {href: '/keys', getAttribute: function(){ return null; }};
key('g'); key('y'); r.push(hit.length, location.href);
A = null; r.push(key('y'));
console.log(JSON.stringify(r));
""")
    assert got == [True, 1, False, 1, False, 1, False, 1, 1, "/keys", False]


def test_y_presses_the_talk_window_button():
    """이슈 #20485 1-3 — 대화 면은 머리(`a.toppop`)가 없고 자기 단추 `a.tk-win` 이 있다. `y` 는 그 단추를 누른다(좁은 창에서 CSS 가 감추면 흘린다)."""
    got = _y("""
A = null; T = {offsetParent: {}, click: function(){ hit.push('win'); }};
var r = [key('y'), hit.join()];
T.offsetParent = null; r.push(key('y'), hit.length);
console.log(JSON.stringify(r));
""")
    assert got == [True, "win", False, 1]


_RA_ROW = """
var forms = [], layer = null, now = 1000;
Date.now = function(){ return now; };
var createElement0 = document.createElement;
document.createElement = function(t){
  var f = createElement0(t), at = {}, ks = [];
  if (t === 'input') return {};
  if (t !== 'form') return f;
  return {setAttribute: function(k, x){ at[k] = x; }, appendChild: function(i){ ks.push(i); }, remove: noop,
    requestSubmit: function(){ var o = {}; ks.forEach(function(i){ o[i.name] = i.value; }); forms.push([this.action, at['data-pl'], at['data-ra-f'], o]); }};
};
document.querySelector = function(s){ return s === 'template[data-ra-menu]' ? {content: {querySelector: function(){ return {value: 'T'}; }},
  getAttribute: function(){ return '/issues?t=work'; }} : null; };
document.querySelectorAll = function(s){ return layer && /details\\.rowmenu\\[open\\]/.test(s) ? [layer] : []; };
function row(ra, iid){
  var d = ra === null ? null : {getAttribute: function(k){ return {'data-ra': ra, 'data-iid': iid, 'data-was': 'open'}[k] || null; }}, r = R0(ra);
  if (d) d.closest = function(){ return r; };
  r.querySelector = function(s){ return s === 'details.ra' ? d : null; };
  return r;
}
function R0(k){ var r = {tagName: 'DIV', classList: CL(), matches: function(){ return false; }, appendChild: noop,
  closest: function(s){ return /^\\.wf-row/.test(s) ? r : null; }, contains: function(a){ return a === r; }}; return r; }
function on(r){ RS = [{row: r, link: r}]; document.activeElement = r; }
"""


def _run_rowacts(body):
    with open(os.path.join(os.path.dirname(ui.__file__), "web", "rowacts.js"), encoding="utf-8") as f:
        src = f.read()
    return _run_keys(_RA_ROW + "(new Function('window', 'document', 'location', %s))(W, document, location);\n" % json.dumps(src) + body)


def test_x_sends_the_row_menus_done_line():
    """이슈 #20619 — `x` 는 행 ⋯ 메뉴의 「완료로」와 같은 폼을 낸다(길 · 되돌리기 · 초점이 하나). 그 줄이 없는 행(닫힌 이슈, 매주 하는 일)은
    아무것도 안 하고, ⋯ 가 없는 행에서도 아무것도 안 보낸다."""
    r = _run_rowacts("""
var out = {}, A = row('done rep pin resv all', '7');
on(A); out.prevented = key('x', 'KeyX').defaultPrevented; out.done = forms.slice();
forms = []; key('x', 'KeyX'); out.twice = forms.length; now += 3100; key('x', 'KeyX'); out.later = forms.length;
forms = []; on(row('wend pin resv all', '8')); key('x', 'KeyX'); out.weekly = forms.length;
on(row('reopen rep', '9')); key('x', 'KeyX'); out.closed = forms.length;
on(row(null, '')); key('x', 'KeyX'); out.bare = forms.length;
on(row('done pin', '10')); layer = {getClientRects: function(){ return [1]; }}; key('x', 'KeyX'); out.layer = forms.length;
console.log(JSON.stringify(out));
""")
    assert r["prevented"] is True
    assert r["done"] == [["/issues/7/state", "done", "done", {"state": "done", "token": "T", "back": "/issues?t=work"}]]
    assert r["twice"] == 0 and r["later"] == 1       # 답이 오기 전에 겹쳐 누른 것은 안 보낸다 — 되돌리기 알림을 덮지 않게
    assert r["weekly"] == r["closed"] == 0
    assert r["bare"] == 0
    assert r["layer"] == 0                           # 메뉴나 창이 떠 있으면 뒤 행을 닫지 않는다


def test_give_pressed_again_waits_with_the_first():
    """이슈 #20619 — 유예 중인 이슈를 또 맡겨도 엔진을 다시 부르지 않는다. 부르면 기다리던 첫 발사가 그 자리에서 나가 되돌릴 틈이 없다. 되돌렸거나
    답이 왔으면(받음 · 거절) 다시 맡길 수 있고, 다른 이슈와 「나중에」는 막지 않는다."""
    r = _run_rowacts("""
var opts = [], D = W.esqRowActs.defer, out = [], o = function(id){ return {id: id, keep: true, refresh: noop}; };
var F = {querySelector: function(){ return null; }}, A = row('give', '7');
W.esqSwipe = {defer: function(f, x){ opts.push(x); }, pending: function(){ return false; }, toast: noop};
function press(id, name){ D(A, F, name || 'give', o(id)); out.push(opts.length); }
press('7'); press('7'); press('8'); press('7', 'later');
opts[0].onUndo(); press('7'); press('7');
opts[3].onSent('timer'); press('7'); opts[4].onFail(); press('7');
console.log(JSON.stringify(out));
""")
    assert r == [1, 1, 2, 3, 4, 4, 5, 6]
