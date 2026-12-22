"""내 메뉴 고치기 화면의 공장값 몫(이슈 #20509 작업 7) — 행과 묶음 머리 ⋯ 끝의 공장값 구획, 이름 곁 글, 담고 거둔 뒤의 화면.

서버 HTML 은 글자로 재고, 스크립트(`web/mymenu.js`·`web/factory.js`)는 서버가 그린 화면을 가짜 DOM 으로 옮겨 진짜를 돌린다. 답은 서버가 실제로
내는 것(`factory_view.handle`)이다. 눈으로 볼 것(폭, 겹침, 터치 크기)은 사본 콘솔 몫이다."""
import json
import re
import sqlite3

import pytest

import config
import factory_basket as fb
import factory_view as fv
import menu_days
import mymenu
import mymenu_page
import plugin_registry
import tracker
import ui
import updateinfo
from test_factory_js import _DOM
from test_fboxmenu_js import _tree
from test_filterbox_js import _HARNESS
from test_sessionchat_js import _node
from test_settingsfind_js import _MORE

MINE = ["/issues", "/plan", "/merge", "/docs"]
CODE = "코드 보기"


@pytest.fixture(autouse=True)
def _plain(monkeypatch):
    for n in ("_MINE", "_HOME", "_TOOLS", "_NAMES", "_TABS", "MANIFEST", "MANIFEST_URL"):
        monkeypatch.setattr(ui, n, getattr(ui, n))
    monkeypatch.setattr(ui, "TAB_LABELS", dict(ui.TAB_LABELS))
    monkeypatch.setattr(config, "BASE_PATH", "")
    monkeypatch.setattr(mymenu, "_PREV", None)
    monkeypatch.setattr(updateinfo, "publish_dir", lambda: "")
    monkeypatch.setattr(menu_days, "state", lambda log_path, today=None: {
        "state": "ok", "days": {}, "lo": "2026-10-29", "hi": "2026-11-27", "at": "2026-11-28 09:32", "err": None})


@pytest.fixture
def pub(monkeypatch, tmp_path):
    monkeypatch.setattr(updateinfo, "publish_dir", lambda: str(tmp_path))


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _menu(name=None, groups=None, order=(), tab=None):
    ui.set_mine(MINE)
    ui.set_tools(order, [], groups or {}, [])
    ui.set_names(name or {}, tab or {})


def _page():
    return mymenu_page.render_page("TOK", {}, "/no/ops.log")


def _row(html, p):
    return re.search(r'<li class="mm-row[^"]*" data-p="%s".*?</li>' % re.escape(p), html, re.S).group(0)


def _box(html, g):
    return re.search(r'<div class="mm-ghead[^"]*" data-g="%s".*?</details></div>' % re.escape(g), html, re.S).group(0)


def _open_tag(piece):
    return piece[:piece.index(">") + 1]


def _sec(piece):
    """⋯ 의 공장값 구획과 그 앞 가름선 — `(가름선이 숨었나, 구획)`. 없으면 None."""
    m = re.search(r'<hr( hidden)?>(<div class="fac-mi".*?</div>)</div></details>', piece, re.S)
    return m and (bool(m.group(1)), m.group(2))


# ── 서버가 그린 것 ────────────────────────────────────────────────────

def test_changed_row_offers_keeping_at_the_end_of_its_menu(pub):
    _menu({"/code": CODE})
    r = _row(_page(), "/code")
    shut, sec = _sec(r)
    assert not shut and 'data-kind="name" data-k="/code" data-cur="코드 보기"' in sec and " hidden" not in _open_tag(sec)
    assert fv.REACH in sec and 'data-fa="put"' in sec and "aria-disabled" not in sec
    assert "「코드」를 「코드 보기」로" in sec and "data-fb" not in r


def test_kept_row_says_so_next_to_the_factory_name_and_offers_undo(conn, pub):
    _menu({"/code": CODE})
    fb.put(conn, "name", "/code")
    r = _row(_page(), "/code")
    assert 'data-fb="담았다"' in _open_tag(r) and 'data-fa="cancel"' in _sec(r)[1]
    assert '<span class="mm-orig">공장 이름 코드</span><span class="mm-orig mm-fb">담았다</span>' in r
    assert 'aria-label="코드 보기, 공장 이름 코드, 담았다 — 이름 바꾸기"' in r
    # 담은 뒤 공장 이름으로 돌려 저장했다 — 구획도 글도 남는다
    _menu()
    r = _row(_page(), "/code")
    assert not _sec(r)[0] and "data-same" not in r and '<span class="sub"><span class="mm-orig mm-fb">「코드 보기」를 담았다</span></span>' in r


def test_filed_row_names_the_issue_without_a_link(conn, pub):
    _menu({"/code": CODE})
    fb.put(conn, "name", "/code")
    iid = tracker.create(conn, "올린 이슈", size="S")
    fb.file(conn, iid, [["name", "/code", CODE]])
    r = _row(_page(), "/code")
    assert f'<span class="mm-orig mm-fb">이슈로 올렸다 #{iid}</span>' in r and "<a " not in r
    assert 'aria-disabled="true"' in _sec(r)[1] and f"이슈로 올렸다 #{iid}</p>" in _sec(r)[1]


def test_screen_outside_the_public_release_says_why(pub, monkeypatch, tmp_path):
    monkeypatch.setitem(plugin_registry.MENU_OWNER, "/code", ("mine", str(tmp_path / "mine")))
    _menu({"/code": CODE})
    sec = _sec(_row(_page(), "/code"))[1]
    assert "공개판에 없는 화면이다" in sec and "data-lock" in sec


def test_unchanged_rows_and_groups_carry_a_folded_section(pub):
    _menu()
    html = _page()
    for piece in (_row(html, "/plan"), _row(html, "/batch"), _box(html, "/inbox")):
        shut, sec = _sec(piece)
        assert shut and "data-same" in _open_tag(sec) and " hidden" in _open_tag(sec) and "data-fb" not in piece


def test_groups_new_group_and_the_template(conn, pub):
    order = [("/issues", ["/issues"]), ("+1", ["/code"])]
    _menu(groups={"/inbox": "받은 일", "+1": "내 묶음"}, order=order)
    fac = dict((g, lb) for g, lb, _i in ui.NAV)["/inbox"]
    h = _box(_page(), "/inbox")
    assert 'data-kind="group" data-k="/inbox" data-cur="받은 일"' in _sec(h)[1] and not _sec(h)[0]
    fb.put(conn, "group", "/inbox")
    html = _page()
    h = _box(html, "/inbox")
    assert 'data-fb="담았다"' in _open_tag(h) and f">공장 이름 {fac} · 담았다</span>" in h
    assert f'aria-label="받은 일 묶음, 공장 이름 {fac}, 담았다 — 이름 바꾸기"' in h
    assert _sec(_box(html, "+1")) is None and "fac-mi" not in _box(html, "+1")
    assert "fac-mi" not in re.search(r'<template class="mm-gtpl">.*?</template>', html, re.S).group(0)


def test_plain_console_page_is_the_page_without_the_factory_parts(conn, pub, monkeypatch):
    """발행하지 않는 관제소 — 공장값 몫이 글자 하나도 없다. 발행하는 관제소의 화면에서 그 몫을 걷으면 같은 글이 된다."""
    _menu({"/code": CODE}, {"/inbox": "받은 일"})
    fb.put(conn, "name", "/code")
    fb.put(conn, "group", "/inbox")
    mine = _page()
    monkeypatch.setattr(updateinfo, "publish_dir", lambda: "")
    plain = _page()
    bare = plain.replace(ui.MYMENU_CSS, "").replace(ui.MYMENU_JS, "")
    assert not re.search(r"fac-|data-f[ab]\b|mm-fb|담았다|data-same", bare)
    assert ui.FACTORY_JS not in plain and ui.FACTORY_CSS not in plain
    assert mine.index(f"<script>{ui.MYMENU_JS}</script>") < mine.index(f"<script>{ui.FACTORY_JS}</script>")
    mine = mine.replace(f"<script>{ui.FACTORY_JS}</script>", "").replace(f"<style>{ui.FACTORY_CSS}</style>", "")
    mine = re.sub(r'<hr(?: hidden)?><div class="fac-mi".*?</div>', "", mine, flags=re.S)
    mine = re.sub(r' data-fb="[^"]*"', "", mine).replace('<span class="mm-orig mm-fb">담았다</span>', "").replace(" · 담았다</span>", "</span>")
    assert mine.replace(", 담았다 — 이름 바꾸기", " — 이름 바꾸기") == plain


def test_page_stands_without_the_parts_when_the_db_fails(pub, monkeypatch):
    _menu({"/code": CODE})

    def broken(*a, **k):
        raise sqlite3.OperationalError("disk I/O error")
    monkeypatch.setattr(fv, "context", broken)
    html = _page()
    assert "fac-mi" not in html.replace(ui.MYMENU_CSS, "").replace(ui.MYMENU_JS, "") and _row(html, "/code")


# ── 화면 스크립트 ─────────────────────────────────────────────────────

_MM = r"""
/* 내 메뉴 스크립트가 더 쓰는 것 — 자식 이음(`>`) 선택자, 끼워 넣기, 복제, 형제 */
El.prototype.matches = function(sel){
  function step(el, ps, i){
    if (!simple(el, ps[i])) return false;
    if (!i) return true;
    if (ps[i - 1] === '>') return !!el.parentElement && step(el.parentElement, ps, i - 2);
    for (var p = el.parentElement; p; p = p.parentElement) if (step(p, ps, i - 1)) return true;
    return false;
  }
  var me = this;
  return sel.split(',').some(function(s){ var ps = s.trim().split(/\s+/); return step(me, ps, ps.length - 1); });
};
var add0 = El.prototype.add;
El.prototype.add = function(c){ if (c.parentElement) c.take(); return add0.call(this, c); };
El.prototype.take = function(){
  var p = this.parentElement, me = this, had = this.contains && this.contains(D && D.activeElement);
  if (!p) return;
  p.kids = p.kids.filter(function(x){ return x !== me; }); p.children = p.children.filter(function(x){ return x !== me; }); this.parentElement = null;
  if (had) D.activeElement = D.body;
};
El.prototype.remove = El.prototype.take;
El.prototype.insertBefore = function(n, at){ if (at === n) return n; if (at) at.before(n); else this.add(n); return n; };
El.prototype.removeChild = function(n){ n.take(); return n; };
El.prototype.select = function(){};
El.prototype.cloneNode = function(){ return build(json(this)); };
function json(e){ return e.nodeType === 3 ? e.nodeValue : [e.tagName.toLowerCase(), Object.assign({}, e.at), e.kids.map(json).filter(function(k){ return k !== ''; })]; }
Object.defineProperty(El.prototype, 'parentNode', {get: function(){ return this.parentElement; }});
Object.defineProperty(El.prototype, 'previousElementSibling', {get: function(){ var p = this.parentElement; return p && p.children[p.children.indexOf(this) - 1] || null; }});
Object.defineProperty(El.prototype, 'nextSibling', {get: function(){ var p = this.parentElement; return p && p.kids[p.kids.indexOf(this) + 1] || null; }});
Object.defineProperty(El.prototype, 'title', {get: function(){ return this.at.title || ''; }, set: function(v){ this.at.title = String(v); }});
Object.defineProperty(El.prototype, 'disabled', {get: function(){ return this.hasAttribute('disabled'); }, set: function(v){ if (v) this.at.disabled = ''; else delete this.at.disabled; }});
/* 앞 가짜의 `classList` 는 다시 못 정한다 — 원소마다 제 것을 단다 */
function dress(me){
  function on(){ return (me.at['class'] || '').split(/\s+/).filter(Boolean); }
  var o = {contains: function(c){ return on().indexOf(c) >= 0; }, add: function(c){ o.toggle(c, true); }, remove: function(c){ o.toggle(c, false); },
    toggle: function(c, v){ var was = o.contains(c), w = v === undefined ? !was : !!v; if (w === was) return w;
      me.at['class'] = (w ? on().concat(c) : on().filter(function(x){ return x !== c; })).join(' '); return w; }};
  Object.defineProperty(me, 'classList', {value: o});
  return me;
}
var build1 = build;
build = function(t){
  var e = build1(t);
  if (e.nodeType === 1) dress(e);
  if (e.tagName === 'TEMPLATE') { var k = e.children[0]; e.kids = []; e.children = []; k.parentElement = null; e.content = {firstElementChild: k}; }
  return e;
};
/* 두 스크립트를 화면 차례로 돌린다. `raw` 는 스크립트가 손대기 전에 부른다 */
function open2(raw){
  begin({});
  D.createElement = function(t){ return dress(new El(t, {})); };
  D.createTextNode = function(v){ return new Text(v); };
  D.body.at.id = '';
  if (raw) raw();
  WIN.scrollTo = function(){};
  var hist = {state: null, replaceState: function(){}}, loc = {href: 'https://x/settings/menu', pathname: '/settings/menu', search: ''};
  var st = {getItem: function(){ return null; }, removeItem: function(){}, setItem: function(){}};
  function T(f, ms){ if (!ms) f(); return 1; }
  function CE(type, x){ this.type = type; this.detail = (x || {}).detail; }
  function fetch(url, x){
    SENT.push([url, Object.fromEntries(x.body)]);
    var a = ANS.shift();
    if (a === 'hold') return new Promise(function(ok){ held.push(function(r){ ok({json: function(){ return Promise.resolve(r); }}); }); });
    if (a === null || a === undefined) return Promise.reject(new Error('끊김'));
    return Promise.resolve({json: function(){ return Promise.resolve(a); }});
  }
  new Function('window', 'document', 'location', 'history', 'sessionStorage', 'fetch', 'setTimeout', 'clearTimeout', 'getComputedStyle', SRC)(
    WIN, D, loc, hist, st, fetch, T, function(){}, function(){ return {lineHeight: '20px'}; });
  new Function('window', 'document', 'location', 'fetch', 'setTimeout', 'clearTimeout', 'CustomEvent', FAC)(WIN, D, loc, fetch, T, function(){}, CE);
}
function seat(k){ return D.querySelectorAll('li.mm-row, .mm-ghead').filter(function(x){ return (x.getAttribute('data-p') || x.getAttribute('data-g')) === k && (x.hasAttribute('data-p') || !!x.closest('.mm-grp')); })[0]; }
function grp(k){ return D.querySelectorAll('.mm-ghead').filter(function(x){ return x.getAttribute('data-g') === k; })[0]; }
function sec(s){ return s.querySelector('.fac-mi'); }
/* 이름 단추 · 묶음 단서 · 메뉴 구획의 글 */
function looks(s){ var b = s.querySelector('button.mm-lb'), g = s.querySelector('.mm-gtag'), f = sec(s), hr = f && f.previousElementSibling;
  return [JSON.stringify(json(b)), g ? [g.textContent, g.hidden] : null, f ? [f.hidden, hr.tagName, hr.hidden] : null]; }
function open1(s){ var d = s.querySelector('details.rowmenu'); d.setAttribute('open', ''); fire(d, 'toggle'); return d; }
function putB(s){ var b = sec(s).querySelector('button'), w = sec(s).querySelector('.mi-sub'); return [b.textContent, b.getAttribute('aria-disabled'), w && w.textContent]; }
function hit(s, act){ var d = open1(s); return press(s.querySelector('[data-fa=' + act + ']')).then(function(){ return d.open; }); }
function rename(s, v){ s.querySelector('button.mm-lb').click(); var i = s.querySelector('input'); i.value = v; fire(i, 'input'); return i; }
function enter(i){ fire(i, 'keydown', {key: 'Enter'}); }
function order(){ return D.querySelector('ol.mm-list').querySelectorAll('.mm-row').map(function(r){ return r.getAttribute('data-p'); }); }
function subs(s){ return s.querySelector('.sub').textContent; }
"""


def _body(html):
    """화면 구역만 — 스크립트와 꾸밈은 진짜 글을 따로 싣는다."""
    return re.search(r'<section class="mm".*?</section>', html, re.S).group(0)


def _run(html, answers, scenario, raw="null", mm=_MM):
    return _node(f"var SRC = {json.dumps(ui.MYMENU_JS)}, FAC = {json.dumps(ui.FACTORY_JS)};\nvar TREE = {json.dumps(_tree(_body(html)), ensure_ascii=False)};\n"
                 + _HARNESS + _MORE + _DOM.replace("new Function('window', 'document', 'location', 'fetch', 'setTimeout', 'clearTimeout', 'CustomEvent', SRC)(",
                                                   "(function(){})(") + mm
                 + f"\nANS = {json.dumps(answers, ensure_ascii=False)};\n(async function(){{ open2({raw});\n" + scenario
                 + "\n})().then(function(r){ console.log(JSON.stringify(r)); });")


def _post(**form):
    return json.loads(json.dumps(fv.handle({k: [v] for k, v in form.items()})[1]))


def test_script_draws_the_same_names_as_the_server(conn, pub):
    """담은 행, 담은 뒤 이름이 달라진 행, 올린 행, 바꾸기만 한 행, 그대로인 행, 바꾼 묶음과 새 묶음 — 첫 그리기가 서버 글을 바꾸지 않는다."""
    order = [("+1", ["/batch"])]
    _menu({"/code": CODE, "/docs": "글", "/batch": "돌림"}, {"/inbox": "받은 일", "+1": "내 묶음"}, order, {"/merge": "큐"})
    for kind, key in (("name", "/code"), ("name", "/docs"), ("name", "/batch"), ("group", "/inbox")):
        fb.put(conn, kind, key)
    iid = tracker.create(conn, "올린 이슈", size="S")
    fb.file(conn, iid, [["name", "/batch", "돌림"]])
    _menu({"/code": CODE, "/docs": "문서들", "/batch": "돌림", "/plan": "할 것"}, {"/inbox": "받은 일", "+1": "내 묶음", "/settings": "고치기"}, order, {"/merge": "큐"})
    keys = ["/code", "/docs", "/batch", "/plan", "/merge", "/issues"]
    got = _run(_page(), [], """
      var ks = %s, gs = D.querySelectorAll('.mm-grp').map(function(b){ return b.getAttribute('data-group-box'); });
      return [WAS, ks.map(function(k){ return looks(seat(k)); }).concat(gs.map(function(k){ return looks(grp(k)); })), gs];""" % json.dumps(keys),
               raw="""function(){ WAS = %s.map(function(k){ return looks(seat(k)); })
                 .concat(D.querySelectorAll('.mm-ghead').filter(function(x){ return !!x.closest('.mm-grp'); }).map(looks)); }""" % json.dumps(keys))
    was, now, gs = got
    assert len(was) == len(now) and "/inbox" in gs and "+1" in gs
    for a, b in zip(was, now):
        assert a == b
    assert "담았다" in was[0][0] and "「글」을 담았다" in was[1][0] and f"#{iid}" in was[2][0]
    assert was[6 + gs.index("/inbox")][1][0].endswith(" · 담았다")


def test_unsaved_name_blocks_keeping_and_discarding_it_restores(pub):
    _menu({"/code": CODE}, {"/inbox": "받은 일"})
    got = _run(_page(), [], """
      var s = seat('/code'), g = grp('/inbox'), out = [];
      open1(s); out.push(putB(s)); s.querySelector('details').removeAttribute('open');
      enter(rename(s, '코드 방')); open1(s); out.push(putB(s)); await hit(s, 'put'); out.push(SENT.length);
      enter(rename(g, '온 일')); open1(g); out.push(putB(g));
      D.querySelector('[data-act=revert]').click();
      open1(s); out.push(putB(s)); open1(g); out.push(putB(g));
      return out;""")
    on = ["공장값으로 담기", None, "「코드」를 「코드 보기」로"]
    assert got[0] == on and got[1] == ["공장값으로 담기", "true", "저장한 뒤에 담는다"] and got[2] == 0
    assert got[3][1:] == ["true", "저장한 뒤에 담는다"] and got[4] == on and got[5][1] is None and "「받은 일」로" in got[5][2]


def test_unchanged_name_unfolds_the_section_only_while_it_differs(pub):
    """바꾸지 않은 행 — 저장 전에 이름을 바꾸면(적는 동안에도) 구획이 펴져 까닭을 말하고, 돌아오면 접힌다."""
    _menu()
    got = _run(_page(), [], """
      function fold(s){ return [sec(s).hidden, sec(s).previousElementSibling.hidden]; }
      var s = seat('/plan'), g = grp('/inbox'), out = [fold(s), fold(g)], i;
      i = rename(s, '할 것'); out.push(fold(s)); open1(s); out.push(putB(s)); enter(i); out.push(fold(s));
      s.querySelector('[data-act=unname]').click(); out.push(fold(s));
      enter(rename(g, '온 일')); out.push(fold(g)); open1(g); out.push(putB(g));
      return out;""")
    off, on, later = [True, True], [False, False], ["공장값으로 담기", "true", "저장한 뒤에 담는다"]
    assert got == [off, off, on, later, on, off, on, later]


def test_keeping_and_undoing_leave_the_drafts_alone(conn, pub):
    _menu({"/code": CODE, "/docs": "글"}, {"/inbox": "받은 일"})
    html = _page()
    a, g, b = _post(act="put", kind="name", key="/code"), _post(act="put", kind="group", key="/inbox"), _post(act="cancel", kind="name", key="/code")
    got = _run(html, [a, g, b], """
      var s = seat('/code'), out = [], d = seat('/docs'), i;
      seat('/plan').querySelector('[data-mv=top]').click();          // 차례 초안
      enter(rename(seat('/merge'), '줄'));                             // 이름 초안
      i = rename(d, '글방');                                           // 고치는 중
      var one = [order(), await hit(s, 'put')];
      out.push(one.concat([subs(s), s.getAttribute('data-fb'), putB(s)[0], s.querySelector('button.mm-lb').getAttribute('aria-label')]));
      await hit(grp('/inbox'), 'put'); out.push([grp('/inbox').querySelector('.mm-gtag').textContent, putB(grp('/inbox'))[0]]);
      await hit(s, 'cancel'); out.push([subs(s), s.hasAttribute('data-fb'), putB(s)]);
      out.push([order(), seat('/merge').getAttribute('data-label'), d.querySelector('input') === i, i.value, D.querySelector('[data-act=save]').disabled]);
      return [out, SENT, [D.activeElement.tagName, s.contains(D.activeElement)]];""")
    out, sent, foc = got
    assert out[0][0][0] == "/plan" and out[0][1] is False
    assert out[0][2:] == ["공장 이름 코드담았다", "담았다", "담기 취소", "코드 보기, 공장 이름 코드, 담았다 — 이름 바꾸기"]
    assert out[1][0].endswith(" · 담았다") and out[1][1] == "담기 취소"
    assert out[2] == ["공장 이름 코드", False, ["공장값으로 담기", None, "「코드」를 「코드 보기」로"]]
    assert out[3] == [out[0][0], "줄", True, "글방", False]
    assert [x[1]["act"] for x in sent] == ["put", "put", "cancel"] and sent[0][1] == {"token": "TOK", "act": "put", "kind": "name", "key": "/code", "seen": CODE}
    assert foc == ["SUMMARY", True]


def test_failed_keep_speaks_next_to_the_name_and_the_same_menu_retries(conn, pub):
    _menu({"/code": CODE}, {"/inbox": "받은 일"})
    html = _page()
    ok = _post(act="put", kind="name", key="/code")
    got = _run(html, [None, None, ok], """
      var s = seat('/code'), g = grp('/inbox'), out = [];
      await hit(s, 'put'); out.push([subs(s), s.querySelector('.bad').textContent, putB(s)[0], D.querySelector('.mm-say').textContent]);
      await hit(g, 'put'); out.push([g.querySelector('.mm-gtag').textContent, g.querySelector('.bad').textContent]);
      await hit(s, 'put'); out.push([subs(s), s.querySelector('.bad')]);
      return out;""")
    assert got[0] == ["공장 이름 코드담지 못했다", "담지 못했다", "공장값으로 담기", "담지 못했다"]
    assert got[1][0].endswith(" · 담지 못했다") and got[1][1] == "담지 못했다"
    assert got[2] == ["공장 이름 코드담았다", None]


def test_refused_keep_brings_the_reason_into_the_menu(conn, pub):
    """그새 다른 창에서 올렸다(409) — 답의 구획이 까닭을 말한다."""
    _menu({"/code": CODE})
    html = _page()
    iid = tracker.create(conn, "올린 이슈", size="S")
    fb.put(conn, "name", "/code")
    fb.file(conn, iid, [["name", "/code", CODE]])
    no = _post(act="put", kind="name", key="/code")
    assert no["ok"] is False
    got = _run(html, [no], """
      var s = seat('/code'); await hit(s, 'put');
      return [subs(s), putB(s), D.querySelector('.mm-say').textContent];""")
    assert got == ["공장 이름 코드담지 못했다", ["공장값으로 담기", "true", f"이슈로 올렸다 #{iid}"], f"담지 못했다 — 이슈로 올렸다 #{iid}"]


def test_name_changed_in_another_tab_is_not_kept(conn, pub):
    _menu({"/code": CODE})
    html = _page()
    _menu({"/code": "다른 이름"})
    no = _post(act="put", kind="name", key="/code", seen=CODE)
    got = _run(html, [no], """
      var s = seat('/code'); await hit(s, 'put');
      return [subs(s), putB(s), D.querySelector('.mm-say').textContent, SENT[0][1].seen];""")
    assert got == ["공장 이름 코드담지 못했다", ["공장값으로 담기", None, "「코드」를 「코드 보기」로"],
                   "담지 못했다 — 그새 다른 창에서 이름을 바꿨다. 화면을 새로 열고 담는다", CODE]
    assert fb.load(conn) == []


def test_answer_folds_the_section_of_a_name_that_is_the_factory_one(conn, pub):
    """담은 뒤 공장 이름으로 돌아온 행을 카드에서 거뒀다면 답의 구획도 접힌 꼴이다 — 처음 그리는 글과 답이 한 함수에서 나온다."""
    _menu()
    out = _post(act="cancel", kind="name", key="/code")
    assert _sec(_row(_page(), "/code"))[1] == out["cell"]["mi"] and "data-same" in out["cell"]["mi"]


def test_answer_after_the_menu_was_opened_again(conn, pub):
    """답이 늦어 그새 이름을 고치고 ⋯ 를 다시 열었다 — 갈린 구획도 저장 전 이름을 잰다."""
    _menu({"/code": CODE})
    html = _page()
    _post(act="put", kind="name", key="/code")
    b = _post(act="cancel", kind="name", key="/code")
    got = _run(html, ["hold"], """
      var s = seat('/code'); await hit(s, 'put'); enter(rename(s, '코드 방')); open1(s);
      await free(0, %s); await tick0();
      return putB(s);""" % json.dumps(b, ensure_ascii=False))
    assert got == ["공장값으로 담기", "true", "저장한 뒤에 담는다"]


def test_reads_nothing_when_the_console_does_not_publish():
    """발행하지 않는 관제소 — 구획이 없어도 이름을 고치고 버리는 길이 그대로 돈다."""
    _menu({"/code": CODE})
    got = _run(_page(), [], """
      var s = seat('/code'); enter(rename(s, '코드 방')); var a = subs(s); D.querySelector('[data-act=revert]').click();
      return [a, s.getAttribute('data-label'), sec(s)];""")
    assert got == ["공장 이름 코드", CODE, None]
