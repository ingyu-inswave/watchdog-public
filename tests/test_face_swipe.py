"""이슈 정보와 대화를 밀어서 오간다 — 뒤로 한 번(이슈 #20111 판 4 결정 49·14).

밀기 엔진 `web/swipe.js` 의 화면 넘기기가 옛 「지금」 서브탭 말고도 이슈의 두 면(정보 `/issues/<n>` · 대화 `/issues/<n>/talk`)을
넘긴다. 이웃은 머리 면 전환 `nav.faces` 의 링크이고, 면을 옮길 때(탭 누름 · 「이 화면」 「대화」 칸 · 밀기 · 서랍 「이슈 정보」 · 대화 제목
덩이)는 폰에서만 `location.replace` 라 몇 번을 오가도 기기의 뒤로 한 번이면 들어오기 전 화면이다. 데스크톱·마우스는 링크 기본이다.

node 위의 가짜 DOM 으로 엔진을 실제로 돌리고(test_swipe_defer_js.py 와 같은 방식), 진짜 콘솔 라우트 위의 390x844 터치 폰은
`tests/live/face-swipe.mjs` 가 잰다. node·Playwright 가 없으면 그 시험만 건너뛴다."""
import json
import os
import re
import shutil
import subprocess

import pytest

import issues
import talkview
import tracker
import ui
from test_codeview import repo  # noqa: F401 — `live` 가 쓰는 저장소 fixture
from test_decpanel_js import PW, needs_browser
from test_phone_top import FIX, HOME, live  # noqa: F401 — 진짜 콘솔 라우트와 고정 자료(이슈 2 는 대화 이슈)


def _node(js):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — swipe.js 면 넘기기 동작 검사를 건너뛴다")
    # 소스는 stdin 으로 넘긴다 — `-e` 인자 하나는 128KB(MAX_ARG_STRLEN) 상한이라, 한글이 \uXXXX 로 늘어난
    # swipe.js 를 싣다가 「Argument list too long」으로 졌다(이슈 #20447).
    p = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


# 가짜 DOM — 엔진이 싣는 동안과 넘기기·누름이 묻는 것만 답한다. 선택자는 태그·.class·[속성]·[속성=값]·#id 의 겹침과 쉼표 목록뿐이다.
_HARNESS = r"""
function CL(el){ this.el = el; }
CL.prototype.list = function(){ return (this.el.attrs['class'] || '').split(/\s+/).filter(Boolean); };
CL.prototype.contains = function(c){ return this.list().indexOf(c) >= 0; };
CL.prototype.add = function(c){ if (!this.contains(c)) this.el.attrs['class'] = this.list().concat([c]).join(' '); };
CL.prototype.remove = function(c){ this.el.attrs['class'] = this.list().filter(function(x){ return x !== c; }).join(' '); };
CL.prototype.toggle = function(c, on){ if (on === undefined) on = !this.contains(c); if (on) this.add(c); else this.remove(c); return on; };
function one(el, s){
  var m = /^([a-zA-Z]*)/.exec(s), tag = m[1], rest = s.slice(tag.length);
  if (tag && el.tagName !== tag.toUpperCase()) return false;
  var re = /\.([\w-]+)|#([\w-]+)|\[([\w-]+)(?:=(?:"([^"]*)"|([^\]]*)))?\]/g, k, n = 0;
  while ((k = re.exec(rest))){
    n += k[0].length;
    if (k[1] && !el.classList.contains(k[1])) return false;
    if (k[2] && el.attrs.id !== k[2]) return false;
    if (k[3]){
      if (!(k[3] in el.attrs)) return false;
      var v = k[4] !== undefined ? k[4] : k[5];
      if (v !== undefined && el.attrs[k[3]] !== v) return false;
    }
  }
  if (n !== rest.length) throw new Error('가짜 DOM 이 모르는 선택자 ' + s);
  return true;
}
function matches(el, sel){
  return sel.split(',').some(function(s){
    s = s.trim(); var parts = s.split(/\s+/);           /* 자손 결합 하나까지 */
    if (parts.length === 1) return one(el, s);
    if (!one(el, parts[1])) return false;
    for (var p = el.parentNode; p && p.attrs; p = p.parentNode) if (one(p, parts[0])) return true;
    return false;
  });
}
function El(tag, attrs){
  this.tagName = tag.toUpperCase(); this.attrs = attrs || {}; this.classList = new CL(this); this.children = [];
  this.parentNode = null; this.style = {}; this.listeners = {}; this.hidden = 'hidden' in this.attrs;
  this.offsetHeight = 40; this.scrollWidth = 100; this.clientWidth = 100; this.pos = 'static'; this.ox = 'visible';
}
El.prototype.getAttribute = function(k){ return k in this.attrs ? this.attrs[k] : null; };
El.prototype.setAttribute = function(k, v){ this.attrs[k] = String(v); };
El.prototype.hasAttribute = function(k){ return k in this.attrs; };
El.prototype.removeAttribute = function(k){ delete this.attrs[k]; if (k === 'style') this.style = {}; };   /* 진짜 DOM 처럼 inline 글을 지운다 */
El.prototype.matches = function(s){ return matches(this, s); };
El.prototype.closest = function(s){ for (var e = this; e && e.attrs; e = e.parentNode) if (matches(e, s)) return e; return null; };
El.prototype.all = function(){ var out = []; this.children.forEach(function(c){ out.push(c); out = out.concat(c.all()); }); return out; };
El.prototype.querySelectorAll = function(s){ return this.all().filter(function(e){ return matches(e, s); }); };
El.prototype.querySelector = function(s){ return this.querySelectorAll(s)[0] || null; };
El.prototype.add = function(c){ this.children.push(c); c.parentNode = this; return c; };
El.prototype.appendChild = El.prototype.add;
El.prototype.removeChild = function(c){ this.children = this.children.filter(function(x){ return x !== c; }); c.parentNode = null; };
El.prototype.remove = function(){ if (this.parentNode) this.parentNode.removeChild(this); };
El.prototype.addEventListener = function(t, f){ (this.listeners[t] = this.listeners[t] || []).push(f); };
Object.defineProperty(El.prototype, 'parentElement', {get: function(){ return this.parentNode && this.parentNode.attrs ? this.parentNode : null; }});
Object.defineProperty(El.prototype, 'nodeType', {get: function(){ return 1; }});
var W = {timers: [], tid: 0, now: 0, nav: [], sel: ''};
function el(tag, attrs, kids){ var e = new El(tag, attrs); (kids || []).forEach(function(k){ e.add(k); }); return e; }
/* face: 'info'|'talk' — 그 면의 문서. phone: 폰 판정, still: 동작 줄이기 */
function boot(src, o){
  o = o || {};
  var info = el('a', {href: '/issues/7#info'}), talk = el('a', {href: '/issues/7/talk'});
  (o.face === 'talk' ? talk : info).setAttribute('aria-current', 'page');
  var nav = el('nav', {'class': 'faces', 'data-iid': '7'}, [info, talk]);
  var top = el('header', {'class': 'top'});
  var wide = el('pre', {'class': 'wide'}); wide.scrollWidth = 600; wide.ox = 'auto';
  var text = el('p', {'class': 'txt'});
  var tt = el('a', {'class': 'tk-tt', href: '/issues/7#info', 'data-face-go': ''});
  var drawer = el('div', {'class': 'tk-drawer', hidden: ''}, [el('a', {'class': 'tk-dt', 'data-d': 'info', href: '/issues/7#info', 'data-face-go': ''})]);
  var dock = el('div', {'class': 'sc-dockwrap'}, [el('textarea', {}), drawer]);
  var main = o.face === 'talk'
    ? el('div', {id: 'sessionchat', 'class': 'sc talk'}, [el('header', {'class': 'hd'}, [nav, tt]), el('div', {'class': 'sc-body'}, [text, wide]), dock])
    : el('div', {'class': 'id-grid'}, [nav, text, wide]);
  var body = el('body', {}, [top, main]), html = el('html', {}, [body]);
  var doc = {body: body, documentElement: html, visibilityState: 'visible', listeners: {},
    addEventListener: El.prototype.addEventListener,
    createElement: function(t){ return new El(t); },
    createTextNode: function(t){ var e = new El('#text'); e.text = t; return e; },
    querySelector: function(s){ return html.querySelector(s); }, querySelectorAll: function(s){ return html.querySelectorAll(s); }};
  var win = {listeners: {}, addEventListener: El.prototype.addEventListener, innerWidth: 390};
  function mm(q){ return {matches: q.indexOf('reduced-motion') >= 0 ? !!o.still : q.indexOf('pointer:coarse') >= 0 ? o.phone !== false : false}; }
  win.matchMedia = mm;
  function st(fn, ms){ W.timers.push({fn: fn, at: W.now + (ms || 0), live: true}); return W.timers.length; }
  function ct(id){ if (W.timers[id - 1]) W.timers[id - 1].live = false; }
  var loc = {href: 'https://h/issues/7', pathname: o.face === 'talk' ? '/issues/7/talk' : '/issues/7', origin: 'https://h',
             replace: function(u){ W.nav.push(['replace', u]); }, assign: function(u){ W.nav.push(['assign', u]); }};
  var gcs = function(e){ return {position: e.pos, overflowX: e.ox}; };
  var gsel = function(){ return {toString: function(){ return W.sel; }, removeAllRanges: function(){}}; };
  var DateX = {now: function(){ return W.now; }};
  win.getComputedStyle = gcs;
  /* 손맛 모듈(web/feel.js)이 엔진보다 먼저 실린다 — 페이지 머리와 같은 차례(test_swipe_defer_js.py 와 같다). `window.Motion` 이
     없으니 스프링은 대체 경로(CSS 전환 + `K.dur` 타이머)로 돈다 */
  var nav0 = {vibrate: function(){}}, ss = {getItem: function(){ return '1'; }, setItem: function(){}};
  [FEEL, src].forEach(function(code){
    new Function('window', 'document', 'navigator', 'location', 'sessionStorage', 'setTimeout', 'clearTimeout',
                 'setInterval', 'clearInterval', 'matchMedia', 'getComputedStyle', 'getSelection', 'Date', code)(
      win, doc, nav0, loc, ss, st, ct, st, ct, mm, gcs, gsel, DateX);
  });
  win.getSelection = gsel;
  W.win = win; W.doc = doc; W.main = main; W.text = text; W.wide = wide; W.tt = tt; W.drawer = drawer; W.dock = dock; W.nav_ = nav;
  W.info = info; W.talk = talk; W.html = html;
  return win.esqSwipe;
}
W.advance = function(ms){
  var end = W.now + ms;
  for (;;){
    var due = W.timers.filter(function(t){ return t.live && t.at <= end; }).sort(function(a, b){ return a.at - b.at; })[0];
    if (!due) break;
    W.now = due.at; due.live = false; due.fn();
  }
  W.now = end;
};
function fire(target, type, ev){
  ev.target = target; ev.type = type; ev.defaultPrevented = false;
  ev.preventDefault = function(){ ev.defaultPrevented = true; }; ev.stopPropagation = function(){};
  (W.doc.listeners[type] || []).forEach(function(f){ f(ev); });
  (W.win.listeners[type] || []).forEach(function(f){ f(ev); });
  return ev;
}
/* 손가락 하나 — x0 에서 x1 까지 가로로, ms 동안 */
function swipe(target, x0, x1, ms){
  var b = {pointerId: 1, isPrimary: true, pointerType: 'touch', button: 0, clientY: 400};
  function e(x){ var o = {}; for (var k in b) o[k] = b[k]; o.clientX = x; return o; }
  fire(target, 'pointerdown', e(x0));
  var steps = 6;
  for (var i = 1; i <= steps; i++){ W.now += ms / steps; fire(target, 'pointermove', e(x0 + (x1 - x0) * i / steps)); }
  var mid = W.main.style.transform || '';            /* 떼기 직전 — 본문이 손가락을 따라온 자리 */
  fire(target, 'pointerup', e(x1));
  return mid;
}
function flush(){ return new Promise(function(r){ setImmediate(r); }).then(function(){ return new Promise(function(r){ setImmediate(r); }); }); }
/* 시계를 ms 만큼 돌리고 스프링(대체 경로 타이머) 끝의 Promise 사슬이 풀릴 때까지 기다린다 */
async function wait(ms){ W.advance(ms); await flush(); W.advance(0); await flush(); }
function click(target, o){ var ev = {button: 0}; for (var k in (o || {})) ev[k] = o[k]; return fire(target, 'click', ev); }
"""


def _run(scenario):
    return _node(f"var FEEL = {json.dumps(str(ui.FEEL_JS))};\nvar SRC = {json.dumps(ui.SWIPE_JS)};\n" + _HARNESS
                 + "(async function(){\n" + scenario + "\n})().catch(function(e){ console.error(e && e.stack || e); process.exit(3); });")


def _out(expr):
    return f"console.log(JSON.stringify({expr}));"


# ── 넘기기 — 이웃은 `nav.faces`, 폰에서만, `location.replace` ──────────────────────────────────

def test_info_face_left_swipe_replaces_to_the_talk_face():
    """정보 면 본문을 왼쪽으로 화면 폭 50% 넘게 밀면 본문이 화면 폭만큼 밖으로 미끄러진 끝에 대화 면으로 `location.replace` 한다
    (스프링 — Motion 이 없는 여기서는 대체 경로의 CSS 전환 `K.dur` 이 끝난 뒤)."""
    r = _run("var S = boot(SRC, {face:'info'}); var mid = swipe(W.text, 320, 100, 400); var before = W.nav.slice();"
             " await wait(S.T.dur);" + _out("{mid: mid, before: before, nav: W.nav, out: W.main.style.transform}"))
    assert r["mid"] == "translateX(-220px)"            # 손가락을 그대로 따라온다
    assert r["before"] == []                           # 미끄러지는 동안은 아직 안 간다
    assert r["out"] == "translateX(-390px)"           # 화면 폭(innerWidth 390)만큼 밖으로 — 스프링 끝자리는 px 값이다
    assert r["nav"] == [["replace", "/issues/7/talk"]]


def test_info_face_fling_counts_like_the_now_subtab():
    """튕김(초당 120px 이상으로 60px 이상)도 넘긴다 — 옛 「지금」 넘기기와 같은 문턱(`T.flingV`·`T.flingMin`)."""
    r = _run("var S = boot(SRC, {face:'info'}); swipe(W.text, 300, 230, 100); await wait(S.T.dur);" + _out("W.nav"))
    assert r == [["replace", "/issues/7/talk"]]
    r = _run("var S = boot(SRC, {face:'info'}); swipe(W.text, 300, 250, 2000); await wait(S.T.dur);" + _out("W.nav"))
    assert r == []                                      # 느리고 짧으면 제자리


def test_info_face_right_swipe_follows_a_third_and_stays():
    """정보 면은 첫 면이다 — 오른쪽 밀기는 1/3 만 따라오고 놓으면 제자리, 어디로도 안 간다."""
    r = _run("var S = boot(SRC, {face:'info'}); var mid = swipe(W.text, 60, 360, 400); await wait(S.T.dur * 2);"
             + _out("{mid: mid, nav: W.nav, end: W.main.style.transform || ''}"))
    assert r["mid"] == "translateX(100px)"
    assert r["nav"] == [] and r["end"] == ""


def test_talk_face_right_swipe_replaces_to_the_info_face():
    """대화 면의 흐름을 오른쪽으로 밀면 정보 면(`#info` 표지 — 산 세션이 있어도 정보 면에 선다)으로 `location.replace`."""
    r = _run("var S = boot(SRC, {face:'talk'}); swipe(W.text, 60, 300, 400); await wait(S.T.dur);" + _out("W.nav"))
    assert r == [["replace", "/issues/7#info"]]
    r = _run("var S = boot(SRC, {face:'talk'}); swipe(W.text, 320, 60, 400); await wait(S.T.dur * 2);" + _out("W.nav"))
    assert r == []                                      # 대화가 끝 면이다


def test_reduced_motion_goes_without_the_slide():
    """동작 줄이기면 전환 없이 바로 간다 — 스프링이 끝자리로 바로 서고(시계를 돌리지 않아도) transform 전환이 걸리지 않는다."""
    r = _run("var S = boot(SRC, {face:'info', still:true}); swipe(W.text, 320, 100, 400);"
             " var tr = W.main.style.transition || '', at = W.main.style.transform; await wait(0);"
             + _out("{nav: W.nav, tr: tr, at: at}"))
    assert r["nav"] == [["replace", "/issues/7/talk"]]
    assert "transform" not in r["tr"] and r["at"] == "translateX(-390px)"


@pytest.mark.parametrize("setup,where", [
    ("", "W.wide"),                                     # 가로로 흐르는 코드 상자·표
    ("W.sel = '고른 글';", "W.text"),                   # 글자를 고르는 중
    ("", "W.dock.children[0]"),                         # 대화 작성 줄
    ("W.drawer.hidden = false;", "W.text"),             # ＋ 서랍이 열린 동안
    ("W.text.setAttribute('data-swipe-l', 'x');", "W.text"),   # 그 방향 행 밀기 표식
])
def test_paging_does_not_start_where_it_belongs_to_something_else(setup, where):
    face = "talk" if "dock" in where or "drawer" in setup else "info"
    r = _run(f"var S = boot(SRC, {{face:'{face}'}}); {setup} var mid = swipe({where}, 320, 60, 400); await wait(S.T.dur * 2);"
             + _out("{nav: W.nav, mid: mid}"))
    assert r == {"nav": [], "mid": ""}


def test_left_edge_is_the_device_back():
    """왼쪽 가장자리 20px 에서 시작한 손짓은 기기 뒤로 몫이다."""
    r = _run("var S = boot(SRC, {face:'talk'}); swipe(W.text, 10, 300, 400); await wait(S.T.dur);" + _out("W.nav"))
    assert r == []


def test_stage_edge_claim_is_not_a_face_swipe():
    """폰 단계 끌기가 표지(`wdStageEdge`)를 단 손짓은 면 넘기기가 아니다(이슈 #20200 판 2) — 같은 손짓이 표지 없이(껍데기 끔) 오면 종전대로 넘긴다."""
    claimed = _run("var S = boot(SRC, {face:'talk'}); var b = {pointerId: 1, isPrimary: true, pointerType: 'touch', button: 0, clientY: 400};"
                   "function e(x, o){ var v = {}; for (var k in b) v[k] = b[k]; v.clientX = x; for (var j in (o || {})) v[j] = o[j]; return v; }"
                   "fire(W.text, 'pointerdown', e(25, {wdStageEdge: true}));"
                   "for (var i = 1; i <= 6; i++){ W.now += 60; fire(W.text, 'pointermove', e(25 + 275 * i / 6)); }"
                   "fire(W.text, 'pointerup', e(300)); await wait(S.T.dur);" + _out("W.nav"))
    off = _run("var S = boot(SRC, {face:'talk'}); swipe(W.text, 25, 300, 400); await wait(S.T.dur);" + _out("W.nav"))
    assert claimed == [] and off != []


def test_not_phone_does_not_page():
    r = _run("var S = boot(SRC, {face:'info', phone:false}); swipe(W.text, 320, 60, 400); await wait(S.T.dur);" + _out("W.nav"))
    assert r == []


# ── 탭 누름·서랍·제목 덩이 — 폰에서만 replace, 아니면 링크 기본 ──────────────────────────────────

@pytest.mark.parametrize("face,link,to", [
    ("info", "W.talk", "/issues/7/talk"),               # 면 탭
    ("talk", "W.info", "/issues/7#info"),
    ("talk", "W.tt", "/issues/7#info"),                 # 대화 제목 덩이
    ("talk", "W.drawer.children[0]", "/issues/7#info"),  # ＋ 서랍 「이슈 정보」
])
def test_face_links_replace_on_phone(face, link, to):
    r = _run(f"var S = boot(SRC, {{face:'{face}'}}); var ev = click({link});" + _out("{nav: W.nav, prevented: ev.defaultPrevented}"))
    assert r == {"nav": [["replace", to]], "prevented": True}


def test_face_links_keep_the_link_default_off_phone():
    """데스크톱·마우스 창은 지금 그대로 — 막지 않고 replace 하지 않는다(링크 기본이 기록을 쌓는다)."""
    r = _run("var S = boot(SRC, {face:'info', phone:false}); var ev = click(W.talk);"
             + _out("{nav: W.nav, prevented: ev.defaultPrevented}"))
    assert r == {"nav": [], "prevented": False}


def test_face_links_leave_new_tab_clicks_and_handled_clicks_alone():
    r = _run("var S = boot(SRC, {face:'info'}); var a = click(W.talk, {ctrlKey:true});"
             " W.doc.listeners.click.unshift(function(e){ e.preventDefault(); }); var b = click(W.talk);"
             + _out("{nav: W.nav, a: a.defaultPrevented}"))
    assert r == {"nav": [], "a": False}


# ── 서버 쪽 — 표식·싣기·「이 화면」 칸 ────────────────────────────────────────────────────────

@pytest.fixture
def conn(monkeypatch):
    import commits
    monkeypatch.setattr(commits, "discover", lambda i: ([], ""))
    c = tracker.connect()
    yield c
    c.close()


def _talk_html(conn):
    iid = tracker.create(conn, "면 넘기기", body="b", state="doing", size="S")
    code, html = talkview.render_page("tok", iid, agents={}, registry=None)
    assert code == 200
    return iid, html


def test_talk_page_loads_the_engine_and_marks_the_info_ways(conn):
    """대화 면이 밀기 엔진을 싣고(넘기기·면 링크 누름), 제목 덩이와 ＋ 서랍 「이슈 정보」가 면을 옮기는 링크라는 표식을 단다."""
    iid, html = _talk_html(conn)
    assert f"<script>{ui.SWIPE_JS}</script>" in html
    assert re.search(r'<a class="tk-tt" href="[^"]*/issues/%d#info"[^>]* data-face-go' % iid, html)
    assert re.search(r'<a class="tk-dt" data-d="info" data-face-go href="[^"]*/issues/%d#info"' % iid, html)
    assert f'<nav class="faces" data-iid="{iid}"' in html
    assert re.search(r'<a href="[^"]*/issues/%d/talk" aria-current="page"' % iid, html)   # 엔진이 읽는 지금 면


def test_issue_talk_cell_presses_the_face_tab(conn):
    """「이 화면」 「대화」 칸은 머리 면 탭(대화)을 대신 누른다 — 그 누름이 폰에서 `location.replace` 라 `{fab:2}` 기록 칸이 남지 않는다
    (web/fab.js 가 우리 칸을 먼저 걷고 popstate 뒤에 누른다)."""
    iid = tracker.create(conn, "칸", body="b", state="doing", size="S")
    acts = dict((k, t) for k, _n, _i, t in issues.detail_acts(iid, pinned=False))
    assert acts["talk"] == "id-talk"
    _, html = issues.render_issue_detail("tok", iid)
    assert html.count('data-pact="id-talk"') == 1
    assert re.search(r'<a href="[^"]*/issues/%d/talk" data-pact="id-talk"' % iid, html)


def test_talk_flow_leaves_horizontal_pans_to_the_engine_on_phone():
    """대화 흐름 상자는 두 손가락을 글자 크기로 받느라(`html.vz-pinch`) `pan-x pan-y` 인데, 폰에서 넘기기가 켜진 동안(`html.sw-page`)은 가로를 엔진에
    준다 — 브라우저가 가로를 가져가면 pointercancel 로 넘기기가 끊긴다."""
    css = ui.TALK_CSS
    assert re.search(r"@media \(max-width:1179px\) and \(pointer:coarse\)\{html\.sw-page\.vz-pinch #sessionchat\.talk>\.sc-body\{touch-action:pan-y\}\}", css)


def test_phone_top_talk_title_reason_no_longer_promises_pan_4():
    rows = dict((s, why) for s, _n, why in ui.PHONE_TOP["/issues/<n>/talk"])
    assert rows["a.tk-tt"] == ("제목 덩이 — 남는다. 누르면 본문 팝업(이슈 #20420 ④)이고 정보 면은 팝업 링크·＋ 서랍 「이슈 정보」·"
                               "오른쪽 밀기로 간다")
    src = open(ui.__file__, encoding="utf-8").read()
    assert "판 4 가" not in src


# ── 라이브 — 390x844 터치 폰, 진짜 콘솔 라우트 ────────────────────────────────────────────────

FACE_JS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "live", "face-swipe.mjs")
needs_js = pytest.mark.skipif(not os.path.isfile(FACE_JS), reason="tests/live/face-swipe.mjs 없음(발행 트리)")


@needs_browser
@needs_js
def test_phone_faces_go_back_once_to_the_screen_before_the_issue(live, tmp_path):  # noqa: F811
    """정보→대화(왼쪽 밀기)→정보(오른쪽 밀기)→대화(면 탭)→정보(＋ 서랍 「이슈 정보」)→대화(「이 화면」 「대화」 칸)→정보(제목 덩이의
    본문 팝업 「정보 면 전체 보기」, 이슈 #20420 ④)
    를 오가도 뒤로 갈 기록이 늘지 않고 `{fab:2}` 칸도 없으며, 기기의 뒤로 한 번이면 들어오기 전 화면이다. 정보 면 오른쪽 밀기는
    제자리. 데스크톱(마우스 1280)의 면 탭은 링크 기본이라 기록이 하나 는다."""
    iid = FIX["talk"]
    spec = {"base": live.base, "iid": iid, "shots": os.environ.get("FACE_SWIPE_SHOTS", "")}
    f = tmp_path / "spec.json"
    f.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    p = subprocess.run(["node", FACE_JS, str(f)], capture_output=True, text=True, timeout=300,
                       env={**os.environ, "HOME": HOME, "PLAYWRIGHT_MODULE": PW})
    assert p.returncode == 0, p.stderr[-3000:]
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert not got.get("fail") and not got["errs"], (got.get("fail"), got["errs"])
    info, talk = f"/issues/{iid}", f"/issues/{iid}/talk"
    assert [s["path"] for s in got["steps"]] == [talk, info, talk, info, talk, info], got["steps"]
    # 기록이 늘지 않는다. 다만 ＋ 서랍(`{bk:1}`, 이슈 #20682)과 「이 화면」 칸(`{fab:1}`)은 펼 때 쌓은 칸을 뒤로 걷은 뒤 옮기므로, 걷힌 칸이
    # 앞으로 가기 쪽에 하나 남아 `history.length` 에 셈된다 — 뒤로 가기 쪽 칸 수는 그대로다(아래 `backOnce`). 기록을 지우는 API 는 없다
    n0 = got["len0"]
    assert [s["len"] for s in got["steps"]] == [n0, n0, n0, n0 + 1, n0 + 1, n0 + 1], got["steps"]
    assert all(s["state"] is None for s in got["steps"]), got["steps"]          # {fab:2} 칸이 남지 않는다
    assert got["stay"] == {"path": info, "len": n0 + 1}                         # 첫 면의 오른쪽 밀기는 제자리
    assert got["backOnce"] == "/keys"
    assert got["desk"]["path"] == talk and got["desk"]["len"] == got["desk"]["len0"] + 1
