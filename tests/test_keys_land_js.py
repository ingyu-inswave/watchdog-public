"""web/keys_page.js 착지(이슈 #20485 6-1, 판단 31·58, 설계 점검 2회차 H1) — 검색 창에서 고른 바로 그 키 줄(`data-kr`=`data-kr-at`)이
표시·초점을 받고, 친 글에 안 맞아도 보인다. 가짜 DOM 은 이 화면이 읽는 선택자만 안다."""
import json

import ui
from test_sessionchat_js import _node

_JS = r"""
function Text(v){ this.nodeType = 3; this.nodeValue = v; }
function El(tag, at, kids){
  this.tagName = tag.toUpperCase(); this.at = at || {}; this.kids = kids || []; this.parentElement = null; this.style = {}; this.open = false; this.ls = {};
  var me = this; this.kids.forEach(function(k){ k.parentElement = me; });
}
El.prototype.getAttribute = function(k){ return k in this.at ? this.at[k] : null; };
El.prototype.setAttribute = function(k, v){ this.at[k] = String(v); };
El.prototype.hasAttribute = function(k){ return k in this.at; };
El.prototype.addEventListener = function(t, f){ (this.ls[t] = this.ls[t] || []).push(f); };
Object.defineProperty(El.prototype, 'children', {get: function(){ return this.kids.filter(function(k){ return k.tagName; }); }});
Object.defineProperty(El.prototype, 'lastElementChild', {get: function(){ var c = this.children; return c[c.length - 1] || null; }});
Object.defineProperty(El.prototype, 'textContent', {get: function(){ return this.kids.map(function(k){ return k.tagName ? k.textContent : k.nodeValue; }).join(''); }});
El.prototype.all = function(){ var o = []; this.children.forEach(function(c){ o.push(c); o = o.concat(c.all()); }); return o; };
El.prototype.querySelectorAll = function(s){
  var me = this, T = function(n){ return n.tagName; };
  if (s === ':scope>section, :scope>details') return this.children.filter(function(c){ return T(c) === 'SECTION' || T(c) === 'DETAILS'; });
  if (s === ':scope>p') return this.children.filter(function(c){ return T(c) === 'P'; });
  if (s === 'kbd, .or') return this.all().filter(function(c){ return T(c) === 'KBD'; });
  if (s === 'p[data-kr]') return this.all().filter(function(c){ return T(c) === 'P' && c.hasAttribute('data-kr'); });
  throw new Error('선택자 모름: ' + s);
};
El.prototype.querySelector = function(s){
  if (s === 'section') return this.all().filter(function(c){ return c.tagName === 'SECTION'; })[0] || null;
  if (s === 'h3, summary>span:not(.msr)') return this.children.filter(function(c){ return c.tagName === 'H3'; })[0]
    || (this.children.filter(function(c){ return c.tagName === 'SUMMARY'; })[0] || {children: []}).children.filter(function(c){ return c.tagName === 'SPAN' && c.at['class'] !== 'msr'; })[0] || null;
  if (s === '[data-wd-fzero]') return null;
  if (s === 'button.pri') return null;
  throw new Error('선택자 모름: ' + s);
};
function row(key, keys, what){ return new El('p', {'data-kr': key}, [new El('span', {}, [new El('kbd', {}, [new Text(keys)])]), new El('span', {}, [new Text(what)])]); }
function build(at){
  var rows = {a1: row('g@a', 'g', '글자 크게'), b1: row('=@b', '=', '글자 작게 — 줄 하나'), b2: row('-@b', '-', '엉뚱한 일')};
  var A = new El('section', {}, [new El('h3', {}, [new Text('가 묶음')]), rows.a1]);
  var B = new El('details', {}, [new El('summary', {}, [new El('span', {'class': 'msr'}, [new Text('expand_more')]), new El('span', {}, [new Text('나 묶음')])]), rows.b1, rows.b2]);
  var fix = new El('div', {'data-kr-at': at}, [A, B]);
  var inp = new El('input', {'data-wd-filter': ''}); var form = new El('form', {}, [inp, fix]); inp.form = form;
  return {rows: rows, A: A, B: B, inp: inp, fix: fix};
}
function run(search, at, wdLand){
  var d = build(at), marks = [], q = (/[?&]q=([^&]*)/.exec(search) || [])[1];
  q = q ? decodeURIComponent(q) : '';
  var doc = {querySelector: function(s){ if (s === 'form [data-wd-filter]') return d.inp; throw new Error(s); }};
  var win = {addEventListener: function(){}, wdLand: wdLand === false ? undefined : {mark: function(el){ marks.push(el.getAttribute('data-kr')); el.setAttribute('data-wd-at', ''); }},
    wdFilter: {match: function(t, _x, hay){ return t.split(/\s+/).every(function(w){ return hay.indexOf(w) >= 0; }); },
      mount: function(inp, eng){ var api = {run: function(){ return eng.apply(q); }}; api.run(); d.eng = eng; d.api = api; return api; }}};
  d.q = function(v){ q = v; d.api.run(); };
  new Function('window', 'document', 'location', 'setTimeout', SRC)(win, doc, {pathname: '/keys', search: search}, function(){});
  d.marks = marks;
  return d;
}
function shown(d){ var o = {}; Object.keys(d.rows).forEach(function(k){ o[k] = d.rows[k].style.display !== 'none'; }); return o; }
function marked(d){ return Object.keys(d.rows).filter(function(k){ return d.rows[k].hasAttribute('data-wd-at'); }); }
"""


def _run(scenario):
    return _node(f"var SRC = {json.dumps(ui.KEYS_PAGE_JS)};\n" + _JS + "\n(function(){\n" + scenario
                 + "\n})();")


def test_keys_land_marks_exact_row_even_if_filtered():
    """`?q=글자&at=<둘째 묶음 둘째 줄>` — 그 줄만 표시를 받고(같은 「글자」에 맞은 다른 줄에는 없다), 「글자」에 안 맞아도 보이며 그 묶음은 열린다."""
    got = _run(r"""
      var r = {}, d = run('?q=%EA%B8%80%EC%9E%90&at=-%40b', '-@b');
      r.marked = marked(d); r.marks = d.marks; r.shown = shown(d); r.open = d.B.open; r.box = d.B.style.display || '';
      r.focusable = d.rows.b2.getAttribute('tabindex');
      // 글을 고치면(친 글이 바뀌면) 붙들던 것을 놓는다 — 이제 글에 맞는 줄만 선다
      d.q('글자 작게');
      r.after = shown(d);
      console.log(JSON.stringify(r));
    """)
    assert got["marked"] == ["b2"] and got["marks"] == ["-@b"]
    assert got["shown"] == {"a1": True, "b1": True, "b2": True}      # b2 는 「글자」에 안 맞는데도 보인다
    assert got["open"] is True and got["box"] == ""
    assert got["after"] == {"a1": False, "b1": True, "b2": False}


def test_keys_land_without_at_or_unknown_row_marks_nothing():
    got = _run(r"""
      var r = {}, a = run('?q=%EA%B8%80%EC%9E%90', ''), b = run('?at=nope%40x', 'nope@x'), c = run('?at=g%40a', 'g@a', false);
      r.none = [marked(a), shown(a)]; r.unknown = [marked(b), shown(b)]; r.nolib = [marked(c), c.marks];
      console.log(JSON.stringify(r));
    """)
    assert got["none"] == [[], {"a1": True, "b1": True, "b2": False}]
    assert got["unknown"][0] == [] and got["nolib"] == [[], []]
