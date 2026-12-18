"""web/fboxmenu.js — 필터 칸의 필터 메뉴(이슈 #20485 6-1, 시안 판단 75~78·83·89·90)의 행동. 서버가 그린 칸(`ui.filter_box(menu=…)`)을
가짜 DOM 으로 옮겨 node 위에서 실제 스크립트를 돌린다.

지키는 것:
- 단추 Enter 는 열고 닫기, ↓ 는 열고 첫 항목으로. 메뉴 안 ↑↓ 는 돈다. Esc 는 닫고 단추로(창 잡기 단계). Tab 은 닫고 기본 이동.
- 켜고 끄는 항목을 고르면 찾기 줄에 `wd:fmenu`(`{key, on}`), 칩·단추 꼴·단추 이름이 따라가고 메뉴는 닫히며 초점은 단추로.
- 칩을 누르면 그 필터만 끄고(`on: false`) 초점은 칸 입력으로. 동작 항목은 `on: null`. 바깥 누름은 닫기만.
"""
import html.parser
import json

import ui
from test_sessionchat_js import _node


class _Tree(html.parser.HTMLParser):
    """HTML → [태그, {속성}, [자식…]] — 글은 문자열 자식. void 원소(input)는 닫지 않는다."""
    VOID = {"input", "br", "img", "hr", "meta", "link"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = ["body", {}, []]
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        node = [tag, {k: ("" if v is None else v) for k, v in attrs}, []]
        self.stack[-1][2].append(node)
        if tag not in self.VOID:
            self.stack.append(node)

    def handle_endtag(self, tag):
        if tag in self.VOID:
            return
        while len(self.stack) > 1:
            if self.stack.pop()[0] == tag:
                break

    def handle_data(self, data):
        self.stack[-1][2].append(data)


def _tree(h):
    t = _Tree()
    t.feed(h)
    return t.root


_HARNESS = r"""
function El(tag, at){
  this.tagName = tag.toUpperCase(); this.at = {}; this.children = []; this.parentElement = null; this.listeners = {};
  for (var k in (at || {})) this.at[k] = String(at[k]);
  var me = this;
  this.classList = {
    contains: function(c){ return (' ' + (me.at['class'] || '') + ' ').indexOf(' ' + c + ' ') >= 0; },
    toggle: function(c, on){
      var cs = (me.at['class'] || '').split(/\s+/).filter(function(x){ return x && x !== c; });
      if (on) cs.push(c);
      me.at['class'] = cs.join(' ');
    }
  };
}
El.prototype.getAttribute = function(k){ return Object.prototype.hasOwnProperty.call(this.at, k) ? this.at[k] : null; };
El.prototype.setAttribute = function(k, v){ this.at[k] = String(v); };
El.prototype.hasAttribute = function(k){ return Object.prototype.hasOwnProperty.call(this.at, k); };
El.prototype.removeAttribute = function(k){ delete this.at[k]; };
Object.defineProperty(El.prototype, 'hidden', {get: function(){ return this.hasAttribute('hidden'); },
  set: function(v){ if (v) this.at.hidden = ''; else delete this.at.hidden; }});
El.prototype.add = function(c){ c.parentElement = this; this.children.push(c); return this; };
El.prototype.addEventListener = function(t, f){ (this.listeners[t] = this.listeners[t] || []).push(f); };
El.prototype.all = function(){ var out = []; this.children.forEach(function(c){ out.push(c); out = out.concat(c.all()); }); return out; };
El.prototype.matches = function(sel){
  var m = /^\[([a-z-]+)(?:="([^"]*)")?\]$/.exec(sel.trim());
  if (!m) throw new Error('선택자 모름: ' + sel);
  return this.hasAttribute(m[1]) && (m[2] === undefined || this.getAttribute(m[1]) === m[2]);
};
El.prototype.closest = function(sel){ for (var e = this; e; e = e.parentElement) if (e.matches && e.matches(sel)) return e; return null; };
El.prototype.querySelectorAll = function(sel){ return this.all().filter(function(e){ return e.matches(sel); }); };
El.prototype.querySelector = function(sel){ return this.querySelectorAll(sel)[0] || null; };
El.prototype.contains = function(n){ for (var e = n; e; e = e.parentElement) if (e === this) return true; return false; };
El.prototype.focus = function(){ D.activeElement = this; };
El.prototype.dispatchEvent = function(ev){ W.events.push(ev.detail); };
function build(t){
  if (typeof t === 'string') return null;
  var e = new El(t[0], t[1]);
  t[2].forEach(function(k){ var c = build(k); if (c) e.add(c); });
  return e;
}
var W = {events: []}, D, WIN;
function boot(tree){
  var body = build(tree);
  D = {body: body, activeElement: body, listeners: {}, addEventListener: El.prototype.addEventListener};
  WIN = {document: D, listeners: {}, addEventListener: function(t, f, cap){ (this.listeners[t] = this.listeners[t] || []).push(f); }};
  function CE(type, o){ this.type = type; this.detail = o.detail; this.bubbles = o.bubbles; }
  new Function('window', 'document', 'CustomEvent', SRC)(WIN, D, CE);
  new Function('window', 'document', 'CustomEvent', SRC)(WIN, D, CE);       // 두 번 실려도 한 벌
  W.body = body;
  W.btn = body.querySelector('[data-wd-fmenu]');
  W.menu = body.querySelector('[role="menu"]');
  W.inp = body.querySelector('[data-wd-filter]');
  W.chip = body.querySelector('[data-wd-fchip]');
  W.items = body.querySelectorAll('[data-fkey]');
  return W;
}
function ev(o){ var e = Object.assign({defaultPrevented: false, detail: 0}, o); e.preventDefault = function(){ e.defaultPrevented = true; };
  e.stopPropagation = function(){ e.stopped = true; }; return e; }
/* 글쇠 — 창 잡기 단계 먼저, 막히지 않았으면 문서 */
function key(k, target, ex){
  var e = ev(Object.assign({key: k, target: target || D.activeElement}, ex || {}));
  (WIN.listeners.keydown || []).forEach(function(f){ f(e); });
  if (!e.stopped) (D.listeners.keydown || []).forEach(function(f){ f(e); });
  return e;
}
function click(target, detail){
  var e = ev({target: target, detail: detail === undefined ? 1 : detail});
  (D.listeners.click || []).forEach(function(f){ f(e); });
  return e;
}
function at(el){ return el === D.activeElement; }
function state(){
  return {open: !W.menu.hidden, exp: W.btn.getAttribute('aria-expanded'), cls: W.btn.getAttribute('class'),
          name: W.btn.getAttribute('aria-label'), chip: !W.chip.hidden, checked: W.items[0].getAttribute('aria-checked')};
}
"""

_MENU = (("필터", (ui.FMenuItem("c", "공장값과 다름", "", 14, False),)),
         ("이동", (ui.FMenuItem("toc", "절로 가기", "toc", None, None),)))


def _run(scenario, menu=_MENU):
    tree = _tree(ui.filter_box("설정", "항목", menu=menu, total=106))
    return _node(f"var SRC = {json.dumps(ui.FBOXMENU_JS)};\nvar TREE = {json.dumps(tree, ensure_ascii=False)};\n"
                 + _HARNESS + "(function(){ boot(TREE);\n" + scenario + "\n})();")


def test_enter_opens_down_focuses_first_esc_returns():
    got = _run(r"""
      var r = {};
      W.btn.focus();
      var e = key('Enter');
      r.enter = [state().open, state().exp, e.defaultPrevented, at(W.btn)];
      click(W.btn, 0);                                   // 글쇠가 낳은 누름은 버린다 — 도로 닫히지 않는다
      r.synth = state().open;
      key('ArrowDown');
      r.down = at(W.items[0]);
      key('ArrowDown'); r.d2 = at(W.items[1]);
      key('ArrowDown'); r.wrap = at(W.items[0]);
      key('ArrowUp'); r.up = at(W.items[1]);
      var x = key('Escape');
      r.esc = [state().open, state().exp, at(W.btn), x.defaultPrevented, !!x.stopped];
      key('Enter'); key('Enter');
      r.toggle = state().open;
      W.btn.focus(); key('ArrowDown');
      r.downOpen = [state().open, at(W.items[0])];
      console.log(JSON.stringify(r));
    """)
    assert got["enter"] == [True, "true", True, True]
    assert got["synth"] is True
    assert got["down"] and got["d2"] and got["wrap"] and got["up"]
    assert got["esc"] == [False, "false", True, True, True]
    assert got["toggle"] is False
    assert got["downOpen"] == [True, True]


def test_pick_checkbox_emits_event_and_shows_chip():
    got = _run(r"""
      var r = {before: state()};
      W.btn.focus(); key('ArrowDown');
      key('Enter');
      r.after = state(); r.events = W.events.slice(); r.focus = at(W.btn);
      W.btn.focus(); key('ArrowDown'); key(' ');
      r.off = state(); r.events2 = W.events.slice(1);
      console.log(JSON.stringify(r));
    """)
    b, a = got["before"], got["after"]
    assert b["chip"] is False and b["cls"] == "fbtn" and b["name"] == "필터 메뉴" and b["checked"] == "false"
    assert got["events"] == [{"key": "c", "on": True}]
    assert a["open"] is False and a["exp"] == "false" and got["focus"]
    assert a["chip"] is True and a["checked"] == "true" and a["cls"] == "fbtn on"
    assert a["name"] == "필터 메뉴 — 켜진 필터 1: 공장값과 다름"
    assert got["events2"] == [{"key": "c", "on": False}] and got["off"]["chip"] is False and got["off"]["cls"] == "fbtn"


def test_action_item_emits_null_and_closes():
    got = _run(r"""
      click(W.btn);
      var r = {opened: state().open};
      click(W.items[1].children[1]);                       // 항목 안 글을 눌러도 항목이다
      r.events = W.events; r.st = state(); r.focus = at(W.btn);
      console.log(JSON.stringify(r));
    """)
    assert got["opened"] is True
    assert got["events"] == [{"key": "toc", "on": None}]
    assert got["st"]["open"] is False and got["st"]["checked"] == "false" and got["focus"]


def test_chip_click_turns_off_and_focuses_input():
    on = (("필터", (ui.FMenuItem("c", "공장값과 다름", "", 14, True),)),)
    got = _run(r"""
      var r = {before: state()};
      click(W.chip.children[0]);
      r.after = state(); r.events = W.events; r.focus = at(W.inp);
      console.log(JSON.stringify(r));
    """, menu=on)
    assert got["before"]["chip"] is True and got["before"]["cls"] == "fbtn on"
    assert got["events"] == [{"key": "c", "on": False}]
    a = got["after"]
    assert a["chip"] is False and a["checked"] == "false" and a["cls"] == "fbtn" and a["name"] == "필터 메뉴"
    assert got["focus"] is True


def test_tab_closes_menu():
    got = _run(r"""
      var r = {};
      W.btn.focus(); key('ArrowDown');
      var e = key('Tab');
      r.item = [state().open, state().exp, e.defaultPrevented];
      W.btn.focus(); key('Enter');
      var e2 = key('Tab');
      r.btn = [state().open, e2.defaultPrevented];
      console.log(JSON.stringify(r));
    """)
    assert got["item"] == [False, "false", False]
    assert got["btn"] == [False, False]


def test_focus_leaving_the_menu_closes_it():
    """Ctrl+K 로 검색 창을 열면 초점이 창의 칸으로 간다 — 가려진 메뉴가 열린 채면 첫 Esc 를 메뉴가 먹는다. 메뉴와 제 단추 사이는 안 닫힌다."""
    got = _run(r"""
      var r = {}, moved = function(t){ t.focus(); (D.listeners.focusin || []).forEach(function(f){ f({target: t}); }); };
      var away = new El('input', {}); W.body.add(away);
      moved(W.btn); key('ArrowDown'); moved(W.items[1]); moved(W.btn); r.inside = state().open;
      moved(away); r.away = [state().open, state().exp, at(away)];
      r.esc = key('Escape', away).defaultPrevented;
      console.log(JSON.stringify(r));
    """)
    assert got == {"inside": True, "away": [False, "false", True], "esc": False}


def test_outside_click_closes_without_moving_focus_and_set_api():
    got = _run(r"""
      var r = {};
      click(W.btn);
      W.inp.focus();
      click(W.inp);
      r.closed = [state().open, at(W.inp)];
      r.set = window_set(W.inp, 'c', true);
      r.st = state(); r.events = W.events.length;
      r.esc = !!key('Escape', W.inp).defaultPrevented;      // 닫힌 메뉴는 Esc 를 받지 않는다 — 칸 몫
      console.log(JSON.stringify(r));
      function window_set(el, k, v){ return WIN.wdFMenu.set(el, k, v); }
    """)
    assert got["closed"] == [False, True]
    assert got["set"] is True and got["st"]["chip"] is True and got["st"]["cls"] == "fbtn on" and got["events"] == 0
    assert got["esc"] is False
