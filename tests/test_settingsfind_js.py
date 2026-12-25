"""web/settingsfind.js·web/settings.js — 설정 화면 필터(이슈 #20485 6-1, 시안 판단 8·10~15·30·31·40·42·45·46)의 행동. 서버가 그린
찾기 줄(`settings_page._find_bar`)과 저장 줄에 시험 칸을 얹어 가짜 DOM 으로 옮기고, 화면이 싣는 차례 그대로 실제 스크립트를 돌린다."""
import json
import re

import findlist
import settings_page
import ui
from test_fboxmenu_js import _tree
from test_filterbox_js import _HARNESS
from test_sessionchat_js import _node

_SRC = "\n".join((ui.FILTERBOX_JS, ui.FBOXMENU_JS, ui.LANDING_JS, ui.SETTINGSFIND_JS, ui.SETTINGS_JS))

_MORE = r"""
/* 선택자 — 쉼표·자손·태그·클래스 여럿·속성(따옴표 있든 없든)·:not([…]) */
function simple(el, s){
  var re = /(:not\()?(?:^([a-z][a-z0-9]*)|\.([\w-]+)|#([\w-]+)|\[([\w-]+)(?:=(?:"([^"]*)"|([^\]]*)))?\])\)?/gi, a, used = 0;
  while ((a = re.exec(s))) {
    used += a[0].length;
    var v = a[6] !== undefined ? a[6] : a[7];
    var ok = a[2] ? el.tagName === a[2].toUpperCase() : a[3] ? el.classList.contains(a[3]) : a[4] ? el.at.id === a[4]
           : el.hasAttribute(a[5]) && (v === undefined || el.getAttribute(a[5]) === v);
    if (a[1] ? ok : !ok) return false;
  }
  if (used !== s.length) throw new Error('선택자 모름: ' + s);
  return true;
}
var match1 = El.prototype.matches;
El.prototype.matches = function(sel){ var me = this; return sel.split(',').some(function(s){ return match1.call(me, s.trim()); }); };
El.prototype.contains = function(n){ for (var e = n; e; e = e.parentElement) if (e === this) return true; return false; };
El.prototype.appendChild = function(c){ return this.add(c), c; };
El.prototype.getClientRects = function(){ for (var e = this; e; e = e.parentElement) if (e.hidden || e.hasAttribute('data-wd-fout') || e.css0) return []; return [1]; };
El.prototype.getBoundingClientRect = function(){ return {top: 0, bottom: 10, height: 10}; };
El.prototype.scrollIntoView = function(){};
El.prototype.focus = function(){ D.activeElement = this; };
El.prototype.removeEventListener = function(){};
El.prototype.dispatchEvent = function(ev){ fire(this, ev.type, ev); };
['id', 'name', 'type'].forEach(function(k){ Object.defineProperty(El.prototype, k, {get: function(){ return this.at[k] || ''; }, set: function(v){ this.at[k] = String(v); }}); });
Object.defineProperty(El.prototype, 'className', {get: function(){ return this.at['class'] || ''; }, set: function(v){ this.at['class'] = v; }});
Object.defineProperty(El.prototype, 'style', {get: function(){ var s = this._st = this._st || {order: '', setProperty: function(){}}; return s; }});
Object.defineProperty(El.prototype, 'classList', {get: function(){ var me = this; return {
  contains: function(c){ return (' ' + (me.at['class'] || '') + ' ').indexOf(' ' + c + ' ') >= 0; },
  toggle: function(c, on){ var cs = (me.at['class'] || '').split(/\s+/).filter(function(x){ return x && x !== c; }); if (on) cs.push(c); me.at['class'] = cs.join(' '); }}; }});
Object.defineProperty(El.prototype, 'offsetHeight', {get: function(){ return 48; }});
var D, WIN, URL, HOLD = false;                     // HOLD — 타이머를 돌리지 않는다(여는 누름이 끝나기 전)
function build(t){
  if (typeof t === 'string') return new Text(t);
  var e = new El(t[0], t[1]);
  if (e.tagName === 'INPUT') { e.defaultValue = e._value; e.checked = e.defaultChecked = e.hasAttribute('checked'); }
  t[2].forEach(function(k){ e.add(build(k)); });
  return e;
}
/* 사건 — 대상에서 문서·창까지 오른다(창 잡기 단계 먼저) */
function fire(target, type, ev){
  ev = ev || {};
  ev.target = ev.target || target; ev.type = type; ev.defaultPrevented = false;
  ev.preventDefault = function(){ ev.defaultPrevented = true; };
  ev.stopPropagation = function(){ ev.stopped = true; };
  (WIN.cap[type] || []).forEach(function(f){ f(ev); });
  for (var e = target; e && !ev.stopped; e = e.parentElement) (e.listeners[type] || []).forEach(function(f){ f(ev); });
  if (!ev.stopped) (D.listeners[type] || []).concat(WIN.bub[type] || []).forEach(function(f){ f(ev); });
  return ev;
}
function start(search, off){
  var body = build(TREE);
  if (off) body.querySelector(off).css0 = true;
  D = {body: body, activeElement: body, listeners: {}, addEventListener: El.prototype.addEventListener, hasFocus: function(){ return true; },
    getElementById: function(id){ return body.all().filter(function(x){ return x.at.id === id; })[0] || null; },
    querySelector: function(s){ return body.querySelector(s); }, querySelectorAll: function(s){ return body.querySelectorAll(s); },
    createElement: function(t){ return new El(t, {}); }, contains: function(n){ return body.contains(n); }};
  WIN = {document: D, cap: {}, bub: {}, innerHeight: 800, scrollTo: function(){}, getComputedStyle: function(){ return {bottom: '0px', position: 'static'}; },
    addEventListener: function(t, f, c){ var m = c === true ? this.cap : this.bub; (m[t] = m[t] || []).push(f); }};
  URL = {pathname: '/settings', search: search || '', hash: ''};
  var hist = {state: null, replaceState: function(s, t, u){ var i = u.indexOf('?'); URL.search = i < 0 ? '' : u.slice(i); }};
  function CE(type, o){ this.type = type; this.detail = o.detail; }
  new Function('window', 'document', 'location', 'history', 'setTimeout', 'clearTimeout', 'CustomEvent', SRC)(
    WIN, D, URL, hist, function(f){ if (!HOLD) f(); return 1; }, function(){}, CE);
  return WIN.wdSetFind;
}
function row(at){ return D.querySelectorAll('.set-row').filter(function(x){ return x.getAttribute('data-at') === at; })[0]; }
function vis(at){ return row(at).getClientRects().length > 0; }
function ord(at){ return Number(row(at).style.order); }
function count(){ return D.querySelector('[data-wd-fcount]').textContent; }
function type(id, v){ var e = D.getElementById(id); e.value = v; fire(e, 'input'); return e; }
function tick(id, v){ var e = D.getElementById(id); e.checked = v; fire(e, 'input'); return e; }
function was(at){ var w = row(at).querySelector('.set-was'); return w.hidden ? null : w.textContent; }
function hid(name){ return D.querySelector('input[name=' + name + ']').value; }
"""


def _row(key, label, *, fo="", fh="", fd=False, cls="", box=False, card="", count=None):
    name = key.replace(".", "_")
    ctl = (f'<input type="checkbox" id="set-{name}" name="{name}" value="1">' if box else f'<input type="text" id="set-{name}" name="{name}" value="가">')
    n = findlist.norm
    cnt = "" if count is None else f'<span class="set-cnt">{count}건</span>'
    return (f'<div class="field set-row{cls}" data-set="{name}" data-fn="{n(label)}" data-fk="{n(key)}" data-fc="{n(card)}" data-fo="{n(fo)}"'
            f' data-fh="{n(fh)}" data-at="{key}"{" data-fd" if fd else ""}><label class="flabel" for="set-{name}">{label}{cnt}</label>'
            f'<div class="set-v">{ctl}</div><div class="set-h"><p class="set-was" hidden></p><div class="meta">{fh}</div></div></div>')


def _card(cid, title, rows):
    return (f'<div class="card set-sec" id="{cid}" data-card="{findlist.norm(title)}"><div class="card-head"><span class="card-title">{title}</span>'
            f'{settings_page.HEAD_N}</div>{rows}</div>')


_LAUNCH = "세션 발사 기본값"
_ROWS = (_row("a.ctx", "컨텍스트 상한", fh="위 모델과 같다", fd=True, card=_LAUNCH) + _row("a.model", "세션 모델", fo="opus sonnet", card=_LAUNCH)
         + _row("a.bad", "하루 수", cls=" set-bad", card=_LAUNCH))


def _run(scenario, *, at="", c=False, q="", count=None):
    cards = [("sec-a", _LAUNCH), ("sec-b", "검색 창에 싣기"), ("sec-k", "단축키"), ("sec-stage", "폰")]
    tail = "".join(f'<div class="card" id="{i}" data-card="{findlist.norm(t)}" data-item data-fn="{findlist.norm(t)}" data-fh="" data-at="{i}">'
                   f'<div class="card-head"><span class="card-title">{t}</span>{settings_page.HEAD_N}</div><a href="/x">열기</a></div>'
                   for i, t in cards[2:])
    # 서버 수 — 칸 넷 + 「단축키」 카드(「폰」 카드는 안 센다)
    bar = settings_page._find_bar(q, c, None, total=5, n_fd=1)
    html = (f'<div class="set" data-set-root data-at="{at}" data-c="{int(c)}">{settings_page._toc(cards)}<div class="set-main">{bar}'
            f'<form class="set-form"><input type="hidden" name="_fq" value=""><input type="hidden" name="_fc" value="">{_card("sec-a", _LAUNCH, _ROWS)}'
            + _card("sec-b", "검색 창에 싣기", _row("search.find.todos", "할 일", box=True, card="검색 창에 싣기", count=count))
            + f'{settings_page._save_bar()}</form>{tail}</div></div>')
    return _node(f"var SRC = {json.dumps(_SRC)};\nvar TREE = {json.dumps(_tree(html), ensure_ascii=False)};\n" + _HARNESS + _MORE
                 + "console.log(JSON.stringify((function(){\n" + scenario + "\n})()));")


def test_norm_is_the_server_rule_verbatim():
    assert f"var norm = {findlist.NORM_JS}" in ui.SETTINGSFIND_JS


def test_rank_orders_name_before_help():
    got = _run("""var F = start('', '#sec-stage'), r = F.apply('모델', false);
      return [r, ord('a.model') < ord('a.ctx'), vis('a.model'), vis('a.ctx'), vis('search.find.todos'), count(),
              D.querySelector('#sec-a .set-hn').textContent, D.querySelectorAll('.set-toc [data-wd-fout]').length];""")
    # 「하루 수」는 저장이 거절한 칸이라 안 맞아도 선다 — 보이는 항목 셋
    assert got == [{"n": 3, "on": False}, True, True, True, False, "항목 3/5건", "3건", 3]


def test_clearing_drops_order_and_counts():
    got = _run("""var F = start('', '#sec-stage'); F.apply('모델'); F.apply('');
      return [row('a.model').style.order, D.getElementById('sec-a').style.order, count(), D.querySelector('#sec-a .set-hn').hidden,
              D.querySelectorAll('[data-wd-fout]').length, D.querySelector('.set-main').hasAttribute('data-filtering')];""")
    assert got == ["", "", "", True, 0, False]


def test_option_word_matches_select_field():
    assert _run("start(); WIN.wdSetFind.apply('sonnet'); return [vis('a.model'), vis('a.ctx')];") == [True, False]


def test_card_title_match_shows_all_rows():
    assert _run("start(); WIN.wdSetFind.apply('발사 기본값'); return ['a.ctx', 'a.model', 'a.bad', 'search.find.todos'].map(vis);") == [True, True, True, False]


def test_factory_chip_ands_with_text():
    got = _run("""var F = start('', '#sec-stage'); row('a.bad').classList.toggle('set-bad', false);
      var r = [F.apply('', true), count(), URL.search, D.querySelector('[data-wd-fchip]').hidden];
      r.push(F.apply('opus', true).n, D.querySelector('[data-wd-fzt]').textContent);
      row('a.ctx').removeAttribute('data-fd');
      F.apply('', true); r.push(D.querySelector('[data-wd-fzt]').textContent, D.querySelector('[data-wd-fzero] a').hidden, D.querySelector('[data-wd-fzero]').hidden);
      return r;""")
    assert got == [{"n": 1, "on": True}, "항목 1/5건", "?c=1", False, 0, "「opus」에 맞는 설정 항목이 없다", "공장값과 다른 항목이 없다", True, False]


def test_factory_card_stays_on_top_of_the_factory_view_without_being_counted():
    """「공장값과 다름」 — 담은 칸을 고르러 온 자리라 올리는 카드가 남는다(이슈 #20509). 항목은 아니라 맞은 수에 안 든다."""
    got = _run("""
      var F = start(), k = D.getElementById('sec-k'), a = D.querySelector('[data-toc=sec-k]'), out = [];
      k.setAttribute('data-fkeep', '');
      function see(){ return [k.getClientRects().length > 0, k.style.order, a.getClientRects().length > 0, k.querySelector('.set-hn').hidden]; }
      out.push([F.apply('', true).n, see()]); out.push([F.apply('없는 글', true).n, see()]);
      out.push([F.apply('단축키', false).n, see()]); out.push([F.apply('', false).n, see()]);
      return out;""")
    # 저장이 거절한 칸(`a.bad`)이 늘 하나 든다
    assert got[0] == [2, [True, "-1", True, True]] and got[1] == [1, [True, "-1", True, True]]
    assert got[2][0] == 2 and got[2][1][3] is False and got[3][1] == [True, "", True, True]


def test_row_that_just_followed_stays_until_the_next_filter():
    """「공장값과 다름」으로 거른 채 따르면 칸이 공장값과 같아진다 — 되돌리기를 누를 자리라 줄은 다시 거를 때까지 남는다(이슈 #20509)."""
    got = _run("""
      var F = start(), r = row('a.ctx'), f = build(['div', {'class': 'meta set-fac done'}, []]), out = [];
      F.apply('', true);
      r.removeAttribute('data-fd'); r.appendChild(f); F.rerun(); out.push(vis('a.ctx')); F.rerun(); out.push(vis('a.ctx'));
      F.apply('컨텍스트', true); out.push(vis('a.ctx')); F.rerun(); out.push(vis('a.ctx')); F.apply('', true); out.push(vis('a.ctx'));
      return out;""")
    assert got == [True, True, False, False, False]


def test_phone_card_counts_only_where_it_is_drawn():
    assert _run("start(); WIN.wdSetFind.apply('폰'); return count();") == "항목 2/6건"          # 폰 — 카드가 선다(거절 칸 하나와 함께)
    assert _run("start('', '#sec-stage'); WIN.wdSetFind.apply('폰'); return count();") == "항목 1/5건"


def test_at_row_stays_visible_when_q_misses():
    got = _run("""start('?q=zzz&at=a.ctx&done=3');
      return [row('a.ctx').hasAttribute('data-wd-fout'), row('a.ctx').hasAttribute('data-wd-at'), D.activeElement.id, vis('a.model'), URL.search];""",
               at="a.ctx", q="zzz")
    assert got == [False, True, "set-a_ctx", False, "?q=zzz"]        # 착지 열쇠와 저장 알림은 한 번 쓰고 주소에서 뗀다


def test_bad_row_stays_visible():
    assert _run("start(); WIN.wdSetFind.apply('zzz'); return [vis('a.bad'), vis('a.model')];") == [True, False]


def test_down_enter_and_escape_walk_between_box_and_first_field():
    got = _run("""var F = start(), inp = D.querySelector('[data-set-find]'), r = []; F.apply('모델');
      WIN._kb0 = {takeEsc: function(e){ if (e.defaultPrevented) return false; e.preventDefault(); return true; }};
      inp.focus(); r.push(fire(inp, 'keydown', {key: 'ArrowDown'}).defaultPrevented, D.activeElement.id);
      r.push(fire(D.activeElement, 'keydown', {key: 'Escape'}).defaultPrevented, D.activeElement === inp);
      r.push(fire(inp, 'keydown', {key: 'Enter'}).defaultPrevented, D.activeElement.id);
      F.apply(''); r.push(fire(row('a.ctx').querySelector('input'), 'keydown', {key: 'Escape'}).defaultPrevented);
      return r;""")
    assert got == [True, "set-a_model", True, True, True, "set-a_model", False]      # 안 걸렀으면 Esc 는 키 바탕 몫이다


def test_toc_panel_lists_matching_sections_and_gives_focus_back():
    got = _run("""var F = start(), back = []; F.apply('모델');
      WIN._kb0 = {takeEsc: function(e){ e.preventDefault(); return true; }, giveBack: function(p, b){ back.push(b.hasAttribute('data-wd-fmenu')); }};
      HOLD = true; fire(D.querySelector('[data-pact="toc"]'), 'click');
      var p = D.querySelector('.set-tocp'), r = [p.hidden, p.getAttribute('role'), p.querySelectorAll('[data-toc]').map(function(a){ return a.textContent; })];
      fire(p, 'keydown', {key: 'Escape'}); r.push(p.hidden, back);
      return r;""".replace("var F = start()", "El.prototype.cloneNode = function(){ var me = this, x = new El(me.tagName, me.at);"
                           " me.kids.forEach(function(k){ x.add(k.nodeType === 3 ? new Text(k.nodeValue) : k.cloneNode()); }); return x; }; var F = start()"))
    assert got == [False, "dialog", [_LAUNCH + "3"], True, [True]]


def test_hidden_changed_rows_are_counted_and_sent():
    got = _run("""var F = start(); type('set-a_model', '나'); F.apply('다른 낱말');
      var r = [D.querySelector('.set-n').textContent, vis('a.model')];
      fire(D.querySelector('.set-form'), 'submit');
      return r.concat(hid('_changed'), hid('_fq'), hid('_fc'));""")
    assert got == ["저장 전 1건 · 필터로 가린 1건 포함", False, "a_model", "다른 낱말", ""]


def test_changed_item_button_reveals_the_masked_field():
    got = _run("""var F = start(); type('set-a_model', '나'); F.apply('다른 낱말');
      fire(D.querySelector('.set-to'), 'click');
      return [vis('a.model'), D.activeElement.id, D.querySelector('.set-n').textContent];""")
    assert got == [True, "set-a_model", "저장 전 1건"]


def test_save_bar_name_leaves_out_the_count_beside_the_label():
    got = _run("""var l = null; var b0 = build; build = function(t){ var e = b0(t); if (e.at && e.at['for'] === 'set-search_find_todos') l = e; return e; };
      start(); tick('set-search_find_todos', true); return [l.textContent, D.querySelector('.set-to-n').textContent];""", count=35)
    assert got == ["할 일35건", "할 일"]


def test_landing_marks_the_section_of_the_row():
    got = _run("""start('?at=a.ctx'); return D.querySelectorAll('.set-toc [aria-current]').map(function(a){ return a.getAttribute('data-toc'); });""", at="a.ctx")
    assert got == ["sec-a"]


def test_landing_on_a_locked_row_keeps_the_tip_off_the_value():
    """잠긴 칸은 값 바로 밑 팀 줄이 초점을 받는다 — 착지에서 풍선이 서면 값을 덮는다(이슈 #20576). 연 칸은 그대로다."""
    got = _run("""var b0 = build; build = function(t){ var e = b0(t); if (e.at && e.at['data-at'] === 'a.ctx' && !e.hasAttribute('data-set-root')) {
        e.querySelectorAll('.set-v').forEach(function(v){ v.at['class'] = 'x'; }); var b = new El('button', {'class': 'tm-b'});
        Object.defineProperty(b, 'classList', {value: {contains: function(c){ return b.at['class'].split(' ').indexOf(c) >= 0; },
          add: function(c){ b.at['class'] += ' ' + c; }}}); e.add(b); } return e; };
      start('?at=a.ctx'); return D.querySelectorAll('.tm-b').map(function(b){ return b.classList.contains('tipoff'); });""", at="a.ctx")
    assert got == [True]


def test_plus_button_steps_above_the_save_bar_only_while_they_overlap():
    got = _run("""start(); var lift = [], top = 700, fab = new El('div', {'class': 'fab'}), main = new El('label', {'class': 'fabmain'});
      fab.add(main); D.body.add(fab); D.documentElement = {style: {setProperty: function(k, v){ lift.push(v); }}};
      fab.getBoundingClientRect = main.getBoundingClientRect = function(){ var up = lift.length ? parseInt(lift[lift.length - 1], 10) : 0;
        return {left: 334, right: 382, top: 731 - up, bottom: 779 - up}; };
      D.querySelector('.set-bar').getBoundingClientRect = function(){ return {left: 10, right: 380, top: top, bottom: top + 92}; };
      type('set-a_model', '나'); fire(D.body, 'scroll');
      top = 500; fire(D.body, 'scroll'); top = 700; fire(D.body, 'scroll');
      type('set-a_model', '가'); return lift;""")
    assert got == ["87px", "0px", "87px", "0px"]                      # 줄이 제자리(500)에 서면 안 비키고, 되돌리면 내려온다


# 남기는 조각(`web/keep.js`)의 대역 — `SET` 이 `set` 의 답이다. 조각이 아예 없는 문서는 남기지 못한 것과 같다
_KEEP = """var SET = true, PUT = [], OWN = {}, s0 = start; start = function(a, b){ var n = Function; Function = function(){ var f = n.apply(null, arguments);
      return function(w){ w.wdKeep = {get: function(){ return null; }, set: function(k, v){ PUT.push([k, JSON.parse(JSON.stringify(v))]); return SET; }, on: function(){},
          own: function(e, ok){ OWN[e.getAttribute('data-set')] = ok; }}; return f.apply(this, arguments); }; };
    try { return s0(a, b); } finally { Function = n; } };
"""


def test_beforeunload_only_when_the_change_was_not_kept():
    ask = """function ask(){ return fire(D.body, 'beforeunload').defaultPrevented; }
      var r = [ask()]; type('set-a_model', '나'); r.push(ask());
      fire(D.querySelector('.set-form'), 'submit'); r.push(ask());
      fire(D.body, 'pageshow'); r.push(ask()); return r;"""
    assert _run(_KEEP + "start(); " + ask) == [False, False, False, False]                 # 남겼다 — 묻지 않는다
    assert _run(_KEEP + "SET = false; start(); " + ask) == [False, True, False, True]      # 못 남겼다 — 뒤로 돌아오면 다시 묻는다
    assert _run("start(); " + ask) == [False, True, False, True]                           # 조각이 없는 문서


def test_only_changed_rows_are_kept_and_a_secret_never_is():
    got = _run(_KEEP + """start(); D.getElementById('set-a_ctx').type = 'password'; D.getElementById('set-a_ctx').defaultValue = '';
      type('set-a_model', '나'); type('set-a_model', '나'); type('set-a_ctx', '비밀'); tick('set-search_find_todos', true);
      var ask = fire(D.body, 'beforeunload').defaultPrevented, n = WIN.wdSetBar.n(), own = JSON.parse(JSON.stringify(OWN));
      type('set-a_ctx', ''); return {put: PUT, ask: ask, n: n, own: own, after: [fire(D.body, 'beforeunload').defaultPrevented, WIN.wdSetBar.n()]};""")
    assert got["put"] == [["settings", {"a_model": {"v": "나", "base": "가"}}],
                          ["settings", {"a_model": {"v": "나", "base": "가"}, "search_find_todos": {"v": "1", "base": "0"}}]]
    assert got["own"]["a_ctx"] is False and got["own"]["a_model"] is True
    assert got["ask"] is True and got["n"] == 3 and got["after"] == [False, 0]      # 비밀 칸은 못 남기니 그것이 있을 때만 묻는다


def test_beforeunload_comes_back_when_the_submit_was_blocked():
    got = _run("""start(); type('set-a_model', '나');
      D.addEventListener('submit', function(e){ e.preventDefault(); });
      fire(D.querySelector('.set-form'), 'submit'); return fire(D.body, 'beforeunload').defaultPrevented;""")
    assert got is True


def test_escape_from_any_place_in_a_card_outside_the_form():
    got = _run("""var F = start(), inp = D.querySelector('[data-set-find]'), a = new El('a', {href: '/y'}); F.apply('단축키');
      D.getElementById('sec-k').add(a); a.focus();
      return [fire(a, 'keydown', {key: 'Escape'}).defaultPrevented, D.activeElement === inp];""")
    assert got == [True, True]


_IO = """var OBS = [], MUT = []; function band(id, on){ OBS[0].f([{target: D.getElementById(id), isIntersecting: on}]); }
  var s0 = start; start = function(a, b){ var n = Function; Function = function(){ var f = n.apply(null, arguments);
      return function(){ WIN.IntersectionObserver = function(f){ this.f = f; this.on = []; OBS.push(this);
          this.observe = function(x){ this.on.push(x.at.id); }; this.unobserve = function(x){ this.on = this.on.filter(function(i){ return i !== x.at.id; }); }; };
        WIN.MutationObserver = function(f){ MUT.push(f); this.observe = function(){}; };
        return f.apply(this, arguments); }; }; try { return s0(a, b); } finally { Function = n; } };
  function now(){ return D.querySelectorAll('.set-toc [aria-current]').map(function(a){ return a.getAttribute('data-toc'); }); }
"""


def test_scroll_keys_release_the_chosen_section_and_the_card_gives_up_its_tabindex():
    got = _run(_IO + """start(); band('sec-a', true);
      var l = D.querySelector('.set-toc [data-toc="sec-k"]'), card = D.getElementById('sec-k'), r = [now()];
      fire(l, 'click'); r.push(now(), card.getAttribute('tabindex'));
      fire(card, 'blur'); r.push(card.hasAttribute('tabindex'));
      band('sec-a', true); r.push(now());
      fire(D.body, 'keydown', {key: 'Shift'}); band('sec-a', true); r.push(now());
      fire(D.body, 'keydown', {key: 'PageDown'}); band('sec-a', true); r.push(now());
      return r;""")
    assert got == [["sec-a"], ["sec-k"], "-1", False, ["sec-k"], ["sec-k"], ["sec-a"]]


def test_a_swapped_card_is_watched_without_a_filter():
    got = _run(_IO + """start(); var main = D.querySelector('.set-main'), old = D.getElementById('sec-k');
      main.children.splice(main.children.indexOf(old), 1);
      main.add(new El('div', {'class': 'card', id: 'sec-new', 'data-card': '새', 'data-item': ''}));
      MUT[0](); return OBS[0].on;""")
    assert got == ["sec-a", "sec-b", "sec-stage", "sec-new"]


def test_every_field_clears_the_stuck_bar_and_the_bottom_tabs():
    rules = re.findall(r"^(\.set-(?:row|main)[^{]*)\{([^}]*)\}", ui._web("settings.css"), re.M)
    got = [(sel, v) for sel, body in rules for v in re.findall(r"scroll-margin:([^;]+)", body)]
    assert len(got) >= 4
    assert [x for x in got if x[1] != "calc(var(--set-bar) + 8px) 0 max(var(--set-pad,0px), var(--set-foot))"] == []


def test_search_toggle_tail():
    got = _run("""start(); tick('set-search_find_todos', true); var r = [was('search.find.todos')];
      var e = D.getElementById('set-search_find_todos'); e.defaultChecked = true; tick('set-search_find_todos', false);
      return r.concat(was('search.find.todos'));""")
    assert got == ["저장 전 — 전 값 끔 · 저장하면 검색 창에 실린다", "저장 전 — 전 값 켬 · 저장하면 검색 창에서 빠진다"]


def test_page_loads_the_modules_in_order():
    html = settings_page.render_page("T")
    at = [html.index(f"<script>{x}</script>") for x in (ui.FILTERBOX_JS, ui.FBOXMENU_JS, ui.LANDING_JS, ui.SETTINGSFIND_JS, ui.SETTINGS_JS)]
    assert at == sorted(at)
