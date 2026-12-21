"""화면 마킹 한 마크에 자리 여럿(이슈 #20485 판 2) — `web/mark.js` 계약을 node 가짜 브라우저로 잰다.

보내는 칸(`places`·그림 칸 `pic<n>`)·자리 상한·화면 묶임·키보드 고르기·빼기와 되돌리기·버리기와 되돌리기·굽기 상한·끌기와 누름·손잡이
방향키·Esc 층. 가짜 브라우저는 `tests/test_sessionchat_mark.py` 의 `_MARK_HARNESS` 의 El 을 쓰고, 창(window)에 굽기(`wdBake`)·손맛 값
(`esqFeel`)·키 바탕(`_kb0`)을 갈아 끼울 수 있게 `boot2` 를 따로 둔다. 실제 화면은 `tests/live/mark-multi.mjs` 가 잰다."""
import json
import subprocess
from pathlib import Path

import pytest

from test_sessionchat_js import _node
from test_sessionchat_mark import MARK_SRC, _MARK_HARNESS

_BOOT2 = r"""
var FOCUS = null;
El.prototype.focus = function(){ FOCUS = this; };
El.prototype.contains = function(x){ for (var e = x; e; e = e.parentElement) if (e === this) return true; return false; };
Object.defineProperty(El.prototype, 'isConnected', {get: function(){ return true; }});
function Parts(){ this.parts = []; }
Parts.prototype.append = function(k, v, f){ this.parts.push([k, typeof v === 'string' ? v : (f || 'blob')]); };
globalThis.FormData = Parts;
globalThis.Image = function(){ var me = this; me.naturalWidth = 3200; me.naturalHeight = 1800;
  Object.defineProperty(me, 'src', {set: function(v){ setImmediate(function(){ me.onload && me.onload(); }); }}); };
function canvas(el){
  el.draws = [];
  el.getContext = function(){ return {drawImage: function(){ el.draws.push([].slice.call(arguments, 1)); }, strokeRect: function(){ el.draws.push(['ring']); }}; };
  el.toBlob = function(cb){ setImmediate(function(){ cb(new Blob(['jpeg'])); }); };
  return el;
}
function boot2(o){
  var W = {calls: [], timers: [], bakes: 0};
  var body = new El('BODY'), html = new El('HTML'), tog = new El('A');
  tog.className = 'topmark'; tog.dataset.token = 'tok';
  if (o.nochrome) body.classList.add('nochrome');
  var doc = {readyState: 'complete', body: body, documentElement: html, listeners: {}, ids: {}, qs: {'.topmark': tog},
    querySelector: function(s){ return this.qs[s] || null; },
    getElementById: function(id){ return this.ids[id] || null; },
    addEventListener: El.prototype.addEventListener,
    createElement: function(t){ var e = new El(t.toUpperCase()); return t === 'canvas' ? canvas(e) : e; },
    elementFromPoint: function(){ return W.target; }};
  Object.defineProperty(doc, 'activeElement', {get: function(){ return FOCUS || body; }});
  function el(cls, text){ var e = new El('DIV'); e.className = cls; e.innerText = text; body.appendChild(e); return e; }
  W.target = el('row', '고칠 줄'); W.other = el('cell', '키보드 칸');
  var win = {innerWidth: 1600, innerHeight: 900, scrollX: 0, scrollY: 0, addEventListener: function(){},
    esqFeel: {K: {slop: 8, undo: 10000, shot: 5000, mkMin: 8, mkStep: 8}, phone: function(){ return !!o.phone; }}};
  if (o.kb0) win._kb0 = {takeEsc: function(e){ if (e.defaultPrevented) return false; e.preventDefault(); return true; },
                         giveBack: function(l, a, b){ (a || b).focus(); }};
  if (o.world) o.world.join(win, o.tab || win);
  if (o.win) Object.assign(win, o.win);
  if (o.bake !== false) win.wdBake = function(){ W.bakes++; return o.bake === 'hang' ? new Promise(function(){}) :
    Promise.resolve({blob: new Blob(['b']), url: '', w: 1600, h: 900}); };
  function fetch(url, opt){ return new Promise(function(res){ W.calls.push({url: url, o: opt || {}, res: res}); }); }
  W.reply = function(c, status, obj){ c.res({ok: status >= 200 && status < 300, status: status, json: function(){ return Promise.resolve(obj); }}); };
  W.went = [];
  W.loc = {pathname: o.path || '/issues', search: '', assign: function(u){ W.went.push(['assign', u, win.__wdDeskPass || 0]); },
    replace: function(u){ W.went.push(['replace', u, win.__wdDeskPass || 0]); }, reload: function(){ W.went.push(['reload']); }};
  W.doc = doc; W.body = body; W.tog = tog; W.win = win;
  W.box = function(){ return body.children.filter(function(c){ return /markbox/.test(c.className); })[0] || null; };
  W.bar = function(){ return body.children.filter(function(c){ return /markbar/.test(c.className); })[0] || null; };
  W.chip = function(){ return body.children.filter(function(c){ return /markchip/.test(c.className); })[0] || null; };
  W.hint = function(){ return W.bar().children[0].textContent; };
  W.bars = function(){ return W.bar().children.slice(1).filter(function(b){ return b.style.display !== 'none'; }).map(function(b){ return b.textContent; }); };
  new Function('document', 'window', 'location', 'fetch', 'setTimeout', 'clearTimeout', SRC)(
    doc, win, W.loc, fetch, function(f, ms){ W.timers.push({f: f, ms: ms}); return W.timers.length; }, function(){});
  W.cfg = function(shot, cap){ W.reply(W.calls[0], 200, {group: null, n: 0, shot: shot, cap: cap || 6}); return flush(); };
  function ev(o2){ return Object.assign({preventDefault: function(){ this.defaultPrevented = true; }, stopPropagation: function(){},
    defaultPrevented: false, clientX: 1, clientY: 1}, o2); }
  W.fire = function(type, o2){ var e = ev(Object.assign({type: type}, o2)); (doc.listeners[type] || []).forEach(function(f){ f(e); }); return e; };
  W.on = function(){ tog.click(); };
  W.click = function(t, o2){ W.fire('click', Object.assign({target: t || W.target}, o2 || {})); };
  W.more = function(){ W.box().querySelector('.mkadd').click(); };
  W.memo = function(t){ var ta = W.box().querySelector('.markmemo'); ta.value = t; ta.listeners.input.forEach(function(f){ f({}); }); };
  W.open = function(){ var b = W.box(); return !!b && !b.classList.contains('mkaway'); };
  W.go = function(){ W.chip().querySelector('.mkc-open').click(); };
  W.press = function(i){ W.box().querySelector('.btns').children[i].click(); };        // 0 담기 · 1 세션 · 2 버리기
  W.save = function(){ W.box().querySelector('.btns').children[0].click(); };
  W.last = function(){ return W.calls[W.calls.length - 1]; };
  W.sent = function(){
    var c = W.last(), b = c.o.body, q = {};
    if (typeof b === 'string') { b.split('&').forEach(function(kv){ var p = kv.split('='); q[p[0]] = decodeURIComponent(p[1]); });
      return {form: 'url', payload: JSON.parse(q.payload), url: c.url}; }
    var pl = b.parts.filter(function(p){ return p[0] === 'payload'; })[0][1];
    return {form: 'multi', names: b.parts.map(function(p){ return p[0]; }), files: b.parts.filter(function(p){ return /^pic/.test(p[0]); }).map(function(p){ return p[1]; }),
            payload: JSON.parse(pl), url: c.url};
  };
  W.posts = function(){ return W.calls.filter(function(c){ return c.o.method === 'POST'; }); };
  W.esc = function(){ return W.fire('keydown', {key: 'Escape'}); };
  return W;
}
/* 같은 출처의 문서 여럿이 나눠 쓰는 저장(이슈 #20568). `tab` 은 창 하나의 `sessionStorage` 다. 저장 모듈의 경합과 실패는 tests/test_mark_store_js.py 가 잰다 */
function world(){
  var o = {ls: {}, pics: {}, docs: []};
  function bag(h, tell){ return {getItem: function(k){ return k in h ? h[k] : null; }, setItem: function(k, v){ h[k] = String(v); tell(k); }, removeItem: function(k){ delete h[k]; tell(k); }}; }
  o.join = function(win, tab){
    var lis = {}, me = {win: win, fire: function(t, e){ (lis[t] || []).forEach(function(f){ f(e || {}); }); }};
    win.addEventListener = function(t, f){ (lis[t] = lis[t] || []).push(f); };
    win.localStorage = bag(o.ls, function(k){ o.docs.forEach(function(d){ if (d !== me && !d.gone) d.fire('storage', {key: k}); }); });
    win.sessionStorage = bag(tab.ss = tab.ss || {}, function(){});
    win.indexedDB = {open: function(){ var rq = {}; setImmediate(function(){
      rq.result = {objectStoreNames: {contains: function(){ return true; }}, close: function(){}, transaction: function(){
        var tx = {objectStore: function(){ function req(f){ var q = {}; q.result = f(); setImmediate(function(){ q.onsuccess && q.onsuccess(); }); return q; }
          return {put: function(v, k){ return req(function(){ o.pics[k] = v; }); }, get: function(k){ return req(function(){ return o.pics[k]; }); },
            getAllKeys: function(){ return req(function(){ return Object.keys(o.pics); }); }, 'delete': function(k){ return req(function(){ delete o.pics[k]; }); }}; }};
        setTimeout(function(){ tx.oncomplete && tx.oncomplete(); }, 5); return tx; }};
      rq.onsuccess(); }); return rq; }};
    o.docs.push(me); win.doc = me;
  };
  o.leave = function(w){ w.win.doc.fire('pagehide'); w.win.doc.gone = true; };       // 문서가 걷힌다
  o.mark = function(){ return JSON.parse(o.ls['wd.mark'] || '{}').mark || null; };
  return o;
}
function settle(){ return new Promise(function(r){ setTimeout(r, 60); }); }
"""


def _run(scenario, src=MARK_SRC):
    return _node(f"var SRC = {json.dumps(src)};\n" + _MARK_HARNESS + _BOOT2
                 + "(async function(){\n" + scenario + "\n})().then(function(r){"
                   "console.log(JSON.stringify(r)); }, function(e){ console.error(e && e.stack || e);"
                   " process.exit(3); });")


def test_crop_sends_two_places_with_two_pictures():
    got = _run(r"""
      var w = boot2({}); await w.cfg('crop');
      w.on(); w.click(); w.more(); w.click(w.other); await flush(); await flush(); await flush();
      w.memo('두 곳 다 좁다'); w.save();
      return w.sent();
    """)
    assert got["form"] == "multi" and got["url"] == "/inbox/mark"
    assert got["names"] == ["token", "id", "payload", "pic1", "pic2"] and got["files"] == ["pic1.jpg", "pic2.jpg"]
    pl = got["payload"]
    assert [(p["n"], p["kind"], p["pic"], p["nopic"]) for p in pl["places"]] == [(1, "el", "pic1", ""), (2, "el", "pic2", "")]
    assert pl["places"][0]["rect"] == {"x": 10, "y": 20, "w": 100, "h": 30} and pl["vw"] == 1600
    assert pl["selector"] == pl["places"][0]["selector"] and pl["excerpt"] == "고칠 줄"


def test_off_sends_urlencoded_with_the_old_eight_fields():
    got = _run(r"""
      var w = boot2({}); await w.cfg('off');
      w.on(); w.click(); w.memo('여기'); w.save();
      return [w.sent(), w.bakes];
    """)
    sent, bakes = got
    assert sent["form"] == "url" and bakes == 0
    pl = sent["payload"]
    assert {k: pl[k] for k in ("path", "title", "vw", "vh", "memo", "selector", "excerpt", "rect")} == {
        "path": "/issues", "title": "", "vw": 1600, "vh": 900, "memo": "여기", "selector": pl["places"][0]["selector"],
        "excerpt": "고칠 줄", "rect": {"x": 10, "y": 20, "w": 100, "h": 30}}
    assert pl["places"] == [{"n": 1, "kind": "el", "selector": pl["selector"], "excerpt": "고칠 줄", "note": "", "pic": "",
                             "nopic": "", "shell": None, "rect": {"x": 10, "y": 20, "w": 100, "h": 30}}]


def test_no_reply_yet_means_no_bake_asset_fetch():
    """설정 응답 전에는 찍지 않는다 — 굽기 자산을 부르지 않는다(GET 하나뿐)."""
    got = _run(r"""
      var w = boot2({bake: false}); w.on(); w.click(); return [w.calls.length, w.bakes];
    """)
    assert got == [1, 0]


def test_seventh_place_is_refused():
    got = _run(r"""
      var w = boot2({}); await w.cfg('off', 6);
      w.on(); w.click();
      for (var i = 0; i < 5; i++) { w.more(); w.click(); }
      var more = w.box().querySelector('.mkadd').style.display, cap = w.box().querySelector('.mknone');
      w.more(); w.click();
      w.memo('여섯'); w.save();
      return [w.sent().payload.places.length, more];
    """)
    assert got == [6, "none"]


def test_other_screen_joins_the_same_mark():
    """다른 화면의 자리도 한 마크에 든다(이슈 #20568) — 몸에 `screens` 와 자리의 `s` 가 서고 맨 위 칸은 첫 화면의 것이다."""
    got = _run(r"""
      var w = boot2({path: '/issues'}); await w.cfg('off');
      w.on(); w.click(); w.more(); w.loc.pathname = '/inbox'; w.click(w.other);
      w.memo('여기'); w.save();
      return w.sent().payload;
    """)
    assert got["screens"] == [{"path": "/issues", "title": "", "vw": 1600, "vh": 900}, {"path": "/inbox", "title": "", "vw": 1600, "vh": 900}]
    assert [(p["n"], p["s"], p["excerpt"]) for p in got["places"]] == [(1, 0, "고칠 줄"), (2, 1, "고칠 줄")]
    assert got["path"] == "/issues" and got["selector"] == got["places"][0]["selector"]


def test_keyboard_click_picks_the_focused_element():
    got = _run(r"""
      var w = boot2({}); await w.cfg('off');
      w.on(); w.click(w.other, {detail: 0}); w.memo('키보드'); w.save();
      var a = w.sent().payload.excerpt;
      var v = boot2({}); await v.cfg('off');
      v.on(); v.click(v.other, {detail: 1}); v.memo('마우스'); v.save();
      return [a, v.sent().payload.excerpt];
    """)
    assert got == ["키보드 칸", "고칠 줄"]


def test_remove_and_undo_place():
    got = _run(r"""
      var w = boot2({}); await w.cfg('off');
      w.on(); w.click(); w.more(); w.click(w.other);
      w.memo('1. 줄이 좁다\n2. 칸도');
      w.box().querySelector('.mklist').children[0].querySelector('.mkx').click();
      var err = w.box().querySelector('.markerr'), said = err.children[0].textContent, n1 = w.box().querySelector('.mklist').children.length;
      err.children[1].click();
      w.save();
      return [said, n1, w.sent().payload.places.map(function(p){ return p.n; })];
    """)
    assert got == ["자리 1을 뺐다 — 메모가 자리 1을 말한다", 1, [1, 2]]


def test_undo_remove_is_refused_at_the_cap():
    """6곳에서 하나 빼고 새로 하나 더한 뒤 되돌리면 7곳이 된다 — 거절하고(상한 글 그대로), 하나 더 빼면 되돌릴 수 있다."""
    got = _run(r"""
      var w = boot2({}); await w.cfg('off', 6);
      w.on(); w.click();
      for (var i = 0; i < 5; i++) { w.more(); w.click(); }
      w.box().querySelector('.mklist').children[0].querySelector('.mkx').click();
      w.more(); w.click();
      var err = w.box().querySelector('.markerr'), n1 = w.box().querySelector('.mklist').children.length;
      err.children[1].click();                                    // 6곳 — 거절
      var hint = w.hint(), n2 = w.box().querySelector('.mklist').children.length, still = !!err.gone;
      w.box().querySelector('.mklist').children[0].querySelector('.mkx').click();
      w.box().querySelector('.markerr').children[1].click();      // 5곳으로 줄인 뒤라 되돌려진다
      var n3 = w.box().querySelector('.mklist').children.length;
      w.memo('여섯'); w.save();
      return [n1, hint, n2, still, n3, w.sent().payload.places.length];
    """)
    assert got == [6, "자리는 6곳까지다", 6, True, 6, 6]


def test_discard_and_undo_mark():
    got = _run(r"""
      var w = boot2({}); await w.cfg('off');
      w.on(); w.click(); w.memo('버릴 뻔');
      w.box().querySelector('.btns').children[2].click();
      var r = [w.box() === null, w.hint(), w.bars()];
      w.bar().children[1].click();
      r.push(w.box() !== null, w.box().querySelector('.markmemo').value);
      w.box().querySelector('.btns').children[2].click(); w.on(); w.click(w.other);    // 버린 뒤 새로 고르면 새 마크
      r.push(w.bar() === null, w.box().querySelector('.markmemo').value);
      return r;
    """)
    assert got[:3] == [True, "마크를 버렸다 — 자리 1곳과 메모", ["되돌리기"]]
    assert got[3:] == [True, "버릴 뻔", True, ""]


def test_bake_over_limit_sends_nopic_fail():
    got = _run(r"""
      var w = boot2({bake: 'hang'}); await w.cfg('crop');
      w.on(); w.click(); w.memo('느리다'); w.save();
      var waiting = w.box().querySelector('.btns').children[0].textContent;
      w.timers.filter(function(t){ return t.ms === 5000; }).forEach(function(t){ t.f(); });
      await flush(); await flush();
      return [waiting, w.sent()];
    """)
    waiting, sent = got
    assert waiting == "그림 기다리는 중…"
    assert sent["form"] == "url" and sent["payload"]["places"][0]["nopic"] == "fail" and sent["payload"]["places"][0]["pic"] == ""


def test_small_move_is_a_press_and_long_drag_is_an_area():
    got = _run(r"""
      async function go(o, dx){
        var w = boot2(o); await w.cfg('off'); w.on();
        var t = w.target, p = {target: t, pointerType: 'mouse', button: 0, pointerId: 1};
        w.fire('pointerdown', Object.assign({clientX: 20, clientY: 25}, p));
        w.fire('pointermove', Object.assign({clientX: 20 + dx, clientY: 25 + dx / 2}, p));
        w.fire('pointerup', Object.assign({clientX: 20 + dx, clientY: 25 + dx / 2}, p));
        w.click(t);
        if (!w.box()) return null;
        w.memo('끌기'); w.save(); var pl = w.sent().payload.places[0];
        return [pl.kind, pl.rect.w, pl.rect.h];
      }
      return [await go({}, 5), await go({}, 20), await go({phone: true}, 20)];
    """)
    assert got[0] == ["el", 100, 30]
    assert got[1] == ["area", 20, 10]
    assert got[2] == ["el", 100, 30]


def test_handle_arrows_step_eight_and_shift_one():
    got = _run(r"""
      var w = boot2({}); await w.cfg('off'); w.on(); w.click();
      var hs = w.box().querySelector('.mkhs').children, se = hs.filter(function(h){ return h.getAttribute('data-c') === 'se'; })[0];
      var labels = hs.map(function(h){ return h.getAttribute('aria-label'); });
      function key(k, sh){ se.listeners.keydown.forEach(function(f){ f({key: k, shiftKey: !!sh, preventDefault: function(){}, stopPropagation: function(){}}); }); }
      key('ArrowRight'); key('ArrowDown', true);
      w.memo('넓힌다'); w.save();
      return [labels, w.sent().payload.places[0].rect];
    """)
    labels, rect = got
    assert labels[3] == "자리 1 넓이 — 오른쪽 아래 손잡이" and len(labels) == 4
    assert rect == {"x": 10, "y": 20, "w": 108, "h": 31}


def test_handle_does_not_grow_past_the_baked_window():
    got = _run(r"""
      var w = boot2({}); await w.cfg('crop'); w.on(); w.click(); await flush(); await flush(); await flush();
      var se = w.box().querySelector('.mkhs').children.filter(function(h){ return h.getAttribute('data-c') === 'se'; })[0];
      for (var i = 0; i < 400; i++) se.listeners.keydown.forEach(function(f){ f({key: 'ArrowRight', preventDefault: function(){}, stopPropagation: function(){}}); });
      w.memo('끝까지'); w.save(); await flush(); await flush();
      var r = w.sent().payload.places[0].rect; return r.x + r.w;
    """)
    assert got == 1600


def test_escape_closes_one_layer_at_a_time_and_gives_focus_back():
    """크게 보기 → 자리 더하기 → 메모 칸 접기. 접어도 마크는 표지로 남고, 표지만 서 있으면 Esc 를 안 먹는다(이슈 #20568 판단 23). `_kb0` 가 있으면 takeEsc·giveBack, 없는 별도 창도 Esc 한 번에 한 층."""
    got = _run(r"""
      async function walk(o){
        var w = boot2(o), r = []; await w.cfg('crop'); w.on(); w.click(); await flush(); await flush(); await flush();
        w.memo('층');
        var th = w.box().querySelector('.mkth'); th.click();
        var view = w.body.children.filter(function(c){ return /mkview/.test(c.className); })[0];
        r.push(!!view);
        w.esc(); r.push(w.body.children.some(function(c){ return /mkview/.test(c.className); }), FOCUS === th);
        w.more(); var e = w.esc(); r.push(e.defaultPrevented, w.box().classList.contains('mkaway'), FOCUS === w.box().querySelector('.mkadd'));
        w.esc(); r.push(w.box().classList.contains('mkaway'), w.chip() !== null, w.box().querySelector('.markmemo').value);
        r.push(w.esc().defaultPrevented, w.chip() !== null);
        return r;
      }
      return [await walk({kb0: true}), await walk({})];
    """)
    for r in got:
        assert r == [True, False, True, True, False, True, True, True, "층", False, True], r


# ── 화면을 넘나드는 마크(이슈 #20568 판 1) ───────────────────────────────────

# 화면이 하나인 마크의 보내는 글. 요소 하나(안 찍기), 요소 둘과 끌어 고름과 자리 메모(찍기), 패널 안, 화면 전체만(폰), 자리를 다 뺀 마크
_SAME = r"""
  var out = [];
  function raw(w){ var b = w.last().o.body; return typeof b === 'string' ? decodeURIComponent(b.split('payload=')[1]) : b.parts.filter(function(p){ return p[0] === 'payload'; })[0][1]; }
  async function rest(){ await flush(); await flush(); await flush(); }
  var a = boot2({}); await a.cfg('off'); a.on(); a.click(); a.memo('여기'); a.press(0); out.push(raw(a));
  var b = boot2({}); await b.cfg('crop'); b.on(); b.click(); await rest(); b.more();
  var p = {target: b.target, pointerType: 'mouse', button: 0, pointerId: 1};
  b.fire('pointerdown', Object.assign({clientX: 20, clientY: 25}, p)); b.fire('pointermove', Object.assign({clientX: 90, clientY: 70}, p));
  b.fire('pointerup', Object.assign({clientX: 90, clientY: 70}, p)); b.click(); await rest(); b.win.scrollY = 120; b.more(); b.click(b.other, {detail: 0}); await rest();
  var note = b.box().querySelector('.mklist').children[1].querySelector('.mkpn'); note.value = '끌어 고른 곳'; note.listeners.input.forEach(function(f){ f({}); });
  b.memo('세 곳 "따옴표"\n둘째 줄'); b.press(0); await rest(); out.push(raw(b));
  var c = boot2({phone: true}); await c.cfg('crop'); c.on(); c.bar().querySelector('.btn').click(); await rest(); c.win.innerHeight = 640; c.memo('전체'); c.press(0); await rest(); out.push(raw(c));
  var d = boot2({bake: 'hang'}); await d.cfg('ring'); d.on(); d.click(); d.memo('못 찍음'); d.press(0);
  d.timers.filter(function(t){ return t.ms === 5000; }).forEach(function(t){ t.f(); }); await rest(); out.push(raw(d));
  var e = boot2({}); await e.cfg('off'); e.on(); e.click(); e.box().querySelector('.mkx').click(); e.memo('자리 없음'); e.press(0); out.push(raw(e));
  return out;
"""
_SAME_TEXT = [
    r'{"path":"/issues","title":"","vw":1600,"vh":900,"memo":"여기","selector":"div.row:nth-child(1)","excerpt":"고칠 줄","rect":{"x":10,"y":20,"w":100,"h":30},"places":[{"n":1,"kind":"el","selector":"div.row:nth-child(1)","excerpt":"고칠 줄","note":"","pic":"","nopic":"","shell":null,"rect":{"x":10,"y":20,"w":100,"h":30}}]}',
    r'{"path":"/issues","title":"","vw":1600,"vh":900,"memo":"세 곳 \"따옴표\"\n둘째 줄","selector":"div.row:nth-child(1)","excerpt":"고칠 줄","rect":{"x":10,"y":20,"w":100,"h":30},"places":[{"n":1,"kind":"el","selector":"div.row:nth-child(1)","excerpt":"고칠 줄","note":"","pic":"pic1","nopic":"","shell":null,"rect":{"x":10,"y":20,"w":100,"h":30}},{"n":2,"kind":"area","selector":"","excerpt":"","note":"끌어 고른 곳","pic":"pic2","nopic":"","shell":null,"rect":{"x":20,"y":25,"w":70,"h":45}},{"n":3,"kind":"el","selector":"div.cell:nth-child(2)","excerpt":"키보드 칸","note":"","pic":"pic3","nopic":"","shell":null,"rect":{"x":10,"y":20,"w":100,"h":30}}]}',
    r'{"path":"/issues","title":"","vw":1600,"vh":900,"memo":"전체","selector":"","excerpt":"","places":[{"n":1,"kind":"whole","selector":"","excerpt":"","note":"","pic":"pic1","nopic":"","shell":null}]}',
    r'{"path":"/issues","title":"","vw":1600,"vh":900,"memo":"못 찍음","selector":"div.row:nth-child(1)","excerpt":"고칠 줄","rect":{"x":10,"y":20,"w":100,"h":30},"places":[{"n":1,"kind":"el","selector":"div.row:nth-child(1)","excerpt":"고칠 줄","note":"","pic":"","nopic":"fail","shell":null,"rect":{"x":10,"y":20,"w":100,"h":30}}]}',
    r'{"path":"/issues","title":"","vw":1600,"vh":900,"memo":"자리 없음","selector":"","excerpt":""}',
]


def test_one_screen_payload_is_the_same_text_as_before():
    """화면이 하나인 마크의 `payload` 는 글자까지 옛것과 같다 — 팀원 갈래의 `markreq.parse` 가 다른 글을 버린다."""
    assert _run(_SAME) == _SAME_TEXT


def test_the_expected_payload_text_is_what_the_old_code_sends():
    """기대 글을 옛 `mark.js`(이 이슈 앞 판)로 다시 낸다. 이력이 없는 사본(공개 발행본)에서는 건너뛴다."""
    p = subprocess.run(["git", "show", "7aa307c9e:web/mark.js"], cwd=Path(__file__).resolve().parent.parent, capture_output=True, text=True)
    if p.returncode:
        pytest.skip("7aa307c9e 가 없는 저장소다")
    assert _run(_SAME, p.stdout) == _SAME_TEXT


def test_next_document_carries_the_mark_and_sends_both_pictures():
    got = _run(r"""
      var o = world(), tab = {}, a = boot2({world: o, tab: tab, path: '/issues'}), r = {}; await a.cfg('crop');
      a.on(); a.click(); await settle(); a.memo('두 화면'); o.leave(a);
      var b = boot2({world: o, tab: tab, path: '/inbox'}); await b.cfg('crop');
      r.chip = [b.open(), b.chip().querySelector('.mkc-open').children[1].children.map(function(e){ return e.textContent; }).join(''), b.win.wdMark.on()];
      b.go(); r.memo = [b.open(), b.box().querySelector('.markmemo').value, b.chip()];
      b.more(); b.click(); await settle(); b.press(0); await settle();
      var s = b.sent(); r.sent = [s.names, s.payload.screens.map(function(c){ return c.path; }), s.payload.places.map(function(p){ return [p.n, p.s, p.pic]; })];
      b.reply(b.last(), 200, {ok: true, group: 5, n: 1}); await settle();
      r.after = [o.mark(), Object.keys(o.pics).length, b.box(), b.chip(), b.win.wdMark.on()];
      return r;
    """)
    assert got["chip"] == [False, "쓰는 마크 · 자리 1곳", False] and got["memo"] == [True, "두 화면", None]
    assert got["sent"] == [["token", "id", "payload", "pic1", "pic2"], ["/issues", "/inbox"], [[1, 0, "pic1"], [2, 1, "pic2"]]]
    assert got["after"] == [None, 0, None, None, False]


def test_two_documents_number_places_apart_and_only_one_box_is_open():
    """창 둘이 번갈아 더해도 번호가 안 겹친다. 칸을 다른 창이 열면 앞 창의 칸은 접히고, 적던 글은 따라간다."""
    got = _run(r"""
      var o = world(), a = boot2({world: o, path: '/issues'}), b = boot2({world: o, path: '/merge'}), r = []; await a.cfg('off'); await b.cfg('off');
      a.on(); a.click(); a.memo('앞 창의 글'); r.push([a.open(), b.open(), b.chip() !== null]);
      b.go(); r.push([a.open(), b.open(), b.box().querySelector('.markmemo').value, a.box().getAttribute('data-fresh-ignore') !== null]);
      b.more(); b.click(); a.go(); a.more(); a.click(); r.push([a.open(), b.open()]);
      r.push(o.mark().places.map(function(p){ return [p.n, p.s]; }));
      return r;
    """)
    assert got == [[True, False, True], [False, True, "앞 창의 글", True], [True, False], [[1, 0], [2, 1], [3, 0]]]


def test_saving_twice_from_two_documents_sends_once():
    got = _run(r"""
      var o = world(), a = boot2({world: o}), b = boot2({world: o, path: '/merge'}), r = []; await a.cfg('off'); await b.cfg('off');
      a.on(); a.click(); a.memo('한 번만'); a.press(0);
      b.go(); b.press(0); r.push([a.posts().length, b.posts().length, b.box().querySelector('.markerr').textContent]);
      a.reply(a.last(), 500, {error: '꽉 찼다'}); await flush(); r.push([a.box().querySelector('.markerr').textContent, o.mark().send]);
      b.press(0); r.push(b.posts().length); b.reply(b.last(), 200, {ok: true, group: 5, n: 1}); await flush();
      r.push([o.mark(), a.box(), a.chip(), b.box()]);
      return r;
    """)
    assert got == [[1, 0, "담는 중이다"], ["꽉 찼다", 0], 1, [None, None, None, None]]


def test_discard_undo_follows_to_the_next_document():
    got = _run(r"""
      var o = world(), tab = {}, a = boot2({world: o, tab: tab}), r = []; await a.cfg('crop');
      a.on(); a.click(); await settle(); a.memo('버릴 뻔'); a.press(2); r.push([o.mark(), a.hint()]); o.leave(a);
      var b = boot2({world: o, tab: tab, path: '/merge'}); await b.cfg('crop');
      r.push([b.hint(), b.bars()]); b.bar().children[1].click(); r.push([b.open(), b.box().querySelector('.markmemo').value]);
      b.press(0); await settle(); r.push(b.sent().names);
      return r;
    """)
    said = "마크를 버렸다 — 자리 1곳과 메모"
    assert got == [[None, said], [said, ["되돌리기"]], [True, "버릴 뻔"], ["token", "id", "payload", "pic1"]]


def test_picking_goes_on_in_the_same_window_only():
    """고르는 중에 화면을 옮기면 그 창의 새 화면이 이어서 고른다 — 다른 창은 아니다."""
    got = _run(r"""
      var o = world(), tab = {}, a = boot2({world: o, tab: tab}); await a.cfg('off'); a.on(); o.leave(a);
      var b = boot2({world: o, tab: tab, path: '/merge'}), c = boot2({world: o, tab: {}, path: '/merge'}); await b.cfg('off'); await c.cfg('off');
      var r = [b.win.wdMark.on(), c.win.wdMark.on()]; b.click(); o.leave(b);
      var d = boot2({world: o, tab: tab}); await d.cfg('off'); r.push(d.win.wdMark.on());
      return r;
    """)
    assert got == [True, False, False]


def test_presses_reach_the_screen_when_not_picking():
    """고르기가 꺼지면 누름이 화면으로 간다. 고른 누름 바로 뒤에 오는 두 번 누름의 둘째만 먹는다."""
    got = _run(r"""
      var w = boot2({}); await w.cfg('off'); w.on();
      function hit(o2){ return [w.fire('pointerdown', Object.assign({target: w.target, button: 0}, o2)).defaultPrevented, w.fire('click', Object.assign({target: w.target, detail: 1}, o2)).defaultPrevented]; }
      var r = [hit({pointerType: 'touch'}), w.fire('click', {target: w.target, detail: 2}).defaultPrevented, hit({pointerType: 'mouse'})];
      w.esc(); r.push(w.open(), hit({pointerType: 'mouse'}));
      return r;
    """)
    assert got == [[True, True], True, [False, False], False, [False, False]]


def test_keeper_branch_keeps_nothing():
    """담당자에게 보내는 갈래에는 쓰는 마크가 없다 — 응답 전에 고른 것도 저장에서 걷고 표지와 이어 고르기도 없다."""
    got = _run(r"""
      var o = world(), tab = {}, w = boot2({world: o, tab: tab, win: {wdMarkKeeper: {start: function(){ return {on: function(){ return false; }, set: function(){}, toggle: function(){}}; }}}});
      w.on(); w.click(); w.more(); var had = o.mark().places.length;
      w.reply(w.calls[0], 200, {to: 'keeper', group: null, n: 0}); await flush();
      return [had, o.mark(), Object.keys(tab.ss), w.box(), w.chip(), w.bar()];
    """)
    assert got == [1, None, [], None, None, None]


def test_leaving_while_baking_waits_for_the_picture():
    """굽는 중에 옮기면 붙들었다가 그림이 저장에 든 뒤 같은 곳으로 잇는다. 셸이 칸을 옮기는 중이었으면 그 표식을 켠 채 잇고, 그새 다른 곳을
    눌렀으면 나중 것만 간다. 다 구운 뒤, 뒤로 가기, 글을 보내는 폼은 붙들지 않는다."""
    got = _run(r"""
      var o = world(), nav, done, w = boot2({world: o, bake: false, win: {navigation: {addEventListener: function(t, f){ nav = f; }}, wdBake: function(){ return new Promise(function(k){ done = function(){ k({blob: new Blob(['b']), url: ''}); }; }); }}});
      await w.cfg('crop'); w.on(); w.click();
      function go(url, how, o2){ var e = Object.assign({cancelable: true, navigationType: how, destination: {url: url, sameDocument: false}, held: false, preventDefault: function(){ this.held = true; }}, o2); nav(e); return e.held; }
      var r = [go('/back', 'traverse'), go('/form', 'push', {formData: {}}), go('/a', 'push')];
      w.win.__wdDeskPass = 1; r.push(go('/merge?wdslot=1', 'replace')); w.win.__wdDeskPass = 0;
      await settle(); r.push(w.went.slice()); done(); await settle(); await settle();
      r.push(w.went, o.mark().places[0].pic, Object.keys(o.pics).length, w.win.__wdDeskPass, go('/b', 'push'));
      return r;
    """)
    assert got == [False, False, True, True, [], [["replace", "/merge?wdslot=1", 1]], "ok", 1, 0, False]


def test_a_cut_off_picture_is_baked_again_on_the_same_screen():
    """붙들지 못한 이동(새로 고침 단추) — 다른 화면에서는 「못 찍음」이고, 그 화면에 다시 서면 그 문서가 이어받아 한 번 굽는다."""
    got = _run(r"""
      var o = world(), tab = {}, a = boot2({world: o, tab: tab, bake: 'hang'}), r = []; await a.cfg('crop'); a.on(); a.click(); o.leave(a);
      r.push(o.mark().places[0].pic);
      var b = boot2({world: o, tab: tab, path: '/merge'}); await b.cfg('crop'); r.push([b.bakes, o.mark().places[0].pic]); o.leave(b);
      var c = boot2({world: o, tab: tab, bake: false, win: {wdBake: function(){ c.bakes++; return Promise.reject(new Error('못 굽는다')); }}});
      c.doc.querySelector = function(s){ return this.qs[s] || (/nth-child/.test(s) ? c.target : null); };
      await c.cfg('crop'); await settle(); c.win.doc.fire('focus'); await settle(); r.push([c.bakes, o.mark().places[0].pic]); o.leave(c);
      var d = boot2({world: o, tab: tab}); d.doc.querySelector = c.doc.querySelector; d.doc.qs['.topmark'] = d.tog;
      await d.cfg('crop'); await settle(); r.push([d.bakes, o.mark().places[0].pic, Object.keys(o.pics).length]);
      return r;
    """)
    assert got == ["bad", [0, "bad"], [1, "bad"], [1, "ok", 1]]


def test_frame_is_found_by_text_when_the_list_moved():
    """돌아온 화면에서 선택자가 다른 행을 잡으면 같은 꼴에서 글이 같은 것을 찾는다. 같은 글이 둘이면 틀을 안 세운다."""
    got = _run(r"""
      async function back(texts){
        var o = world(), tab = {}, a = boot2({world: o, tab: tab}); await a.cfg('off'); a.on(); a.click(); o.leave(a);
        var b = boot2({world: o, tab: tab}), rows = texts.map(function(t, i){ var e = new El('DIV'); e.innerText = e.textContent = t; e.className = 'row';
          e.getBoundingClientRect = function(){ return {left: 10, top: 100 * i, width: 100, height: 30, right: 110, bottom: 100 * i + 30}; }; b.body.appendChild(e); return e; });
        b.doc.querySelector = function(s){ return this.qs[s] || (/nth-child/.test(s) ? rows[0] : null); }; b.doc.querySelectorAll = function(){ return rows; };
        await b.cfg('off');
        var layer = b.body.children.filter(function(c){ return /mklayer/.test(c.className); })[0];
        return layer.children.map(function(f){ return f.style.top; });
      }
      return [await back(['고칠 줄', '다른 줄']), await back(['새 줄', '다른 줄', '고칠 줄']), await back(['새 줄', '고칠 줄', '고칠 줄'])];
    """)
    assert got == [["0px"], ["200px"], []]


# ── 겉모습의 새 동작(이슈 #20568 작업 4) ─────────────────────────────

_LOOK = r"""
function texts(e){ return e.textContent + e.children.map(texts).join(''); }
function shown(e){ return !!e && e.style.display !== 'none'; }
function chipText(w){ var c = w.chip(); return c && texts(c.querySelector('.mkc-open').children[1]); }
function groups(w){ return w.box().querySelector('.mkgs').children.map(function(g){ return {name: g.nm.textContent, no: g.no.textContent, word: g.wd.textContent,
  head: shown(g.hd), open: shown(g.ol), go: shown(g.go), rows: g.ol.children.length}; }); }
function frames(w){ var l = w.body.children.filter(function(c){ return /mklayer/.test(c.className); })[0]; return l ? l.children.map(function(f){ return f.getAttribute('data-n'); }) : []; }
function clock(ms){ var R = Date; globalThis.Date = class extends R { constructor(){ if (arguments.length) super(arguments[0]); else super(R.now() + ms); } static now(){ return R.now() + ms; } }; }
function tick(w, ms){ w.timers.filter(function(t){ return t.ms === ms; }).slice(-1).forEach(function(t){ t.f(); }); }
/* 화면 a 에서 자리 하나와 메모, 화면 b 에서 자리 하나. b 의 칸이 열려 있다 */
async function two(o, tab, shot){
  var a = boot2({world: o, tab: tab, path: '/issues'}); a.doc.title = '이슈'; await a.cfg(shot || 'off', 12); a.on(); a.click(); a.memo('두 화면'); await settle(); o.leave(a);
  var b = boot2({world: o, tab: tab, path: '/merge'}); b.doc.title = '머지 큐'; await b.cfg(shot || 'off', 12); b.chip().querySelector('.mkc-add').click(); b.click(); await settle();
  return b;
}
"""


def _look(scenario):
    return _run(_LOOK + scenario)


def test_chip_says_how_many_places_and_how_long_ago():
    got = _look(r"""
      var o = world(), tab = {}, a = boot2({world: o, tab: tab}), r = []; await a.cfg('off'); a.on(); r.push(chipText(a)); a.click(); r.push(chipText(a));
      a.memo('한 줄'); a.box().fold.click(); r.push(chipText(a)); a.chip().querySelector('.mkc-add').click(); r.push([a.win.wdMark.on(), a.chip()]); a.esc(); r.push(chipText(a));
      var t = o.mark().t; [29, 31, 200, 3000].forEach(function(m){ var real = Date.now; Date.now = function(){ return t + m * 60000; }; a.win.doc.fire('focus'); a.win.doc.fire('storage', {key: 'wd.mark'}); r.push(chipText(a)); Date.now = real; });
      return r;
    """)
    n = "쓰는 마크 · 자리 1곳"
    assert got == [None, None, n, [True, None], n, n, n + " · 31분 전", n + " · 3시간 전", n + " · 2일 전"]


def test_chip_without_places_says_memo_only():
    got = _look(r"""
      var o = world(), a = boot2({world: o}); await a.cfg('off'); a.on(); a.click(); a.memo('글만'); a.box().querySelector('.mkx').click(); a.box().fold.click();
      return chipText(a);
    """)
    assert got == "쓰는 마크 · 메모만"


def test_chip_stands_in_the_focused_slot_only():
    """탭 셸의 칸 둘 — 쓰는 칸에만 선다. 다른 칸에 메모 칸이 보이면 어디에도 안 선다. 패널(`nochrome`)에는 안 세운다."""
    got = _look(r"""
      var o = world(), tab = {}, r = [], front = '1', slots = [];
      function slot(id, path){
        var frame = {isConnected: true, getAttribute: function(){ return id; }, closest: function(){ return {}; }, getBoundingClientRect: El.prototype.getBoundingClientRect, ownerDocument: null};
        var w = boot2({world: o, tab: tab, path: path, win: {parent: P, frameElement: frame}}); frame.contentDocument = {hidden: false, querySelector: function(s){ return s === '.markbox' ? w.box() : null; }}; slots.push(frame); return w;
      }
      var P = {document: {documentElement: new El('HTML'), getElementById: function(){ return null; }, addEventListener: function(){}, removeEventListener: function(){}, querySelector: function(){ return null; }, querySelectorAll: function(){ return slots; }, body: new El('BODY')},
        wdDesk: {front: function(){ return front; }}, addEventListener: function(){}, removeEventListener: function(){}, innerWidth: 1600, innerHeight: 900};
      var a = slot('1', '/issues'), b = slot('2', '/merge'); await a.cfg('off'); await b.cfg('off');
      function wake(){ [a, b].forEach(function(w){ w.win.doc.fire('storage', {key: 'wd.mark'}); w.win.doc.fire('focus'); }); }
      a.on(); a.click(); a.memo('글'); wake(); r.push([a.chip() !== null, b.chip() !== null]);
      front = '2'; wake(); r.push([a.chip() !== null, b.chip() !== null]);
      front = '1'; a.box().fold.click(); wake(); r.push([a.chip() !== null, b.chip() !== null]);
      front = '2'; wake(); r.push([a.chip() !== null, b.chip() !== null]);
      return r;
    """)
    assert got == [[False, False], [False, False], [True, False], [False, True]]


def test_nochrome_documents_have_no_chip():
    got = _look(r"""
      var o = world(), a = boot2({world: o}); await a.cfg('off'); a.on(); a.click(); a.memo('글'); a.box().fold.click();
      var b = boot2({world: o, path: '/issues/3', nochrome: true}); await b.cfg('off');
      return [a.chip() !== null, b.chip() === null];
    """)
    assert got == [True, True]


def test_groups_fold_by_screen_and_one_screen_has_no_head():
    """화면마다 한 묶음 — 이 화면은 펴고 다른 화면은 적은 글(없으면 화면의 글) 한 줄로 접는다. 화면이 하나면 머리가 없다."""
    got = _look(r"""
      var o = world(), tab = {}, r = [], a = boot2({world: o, tab: {}, path: '/issues'}); a.doc.title = '이슈'; await a.cfg('off', 12); a.on(); a.click(); r.push([groups(a), shown(a.box().tip)]); a.press(2); clock(20000);
      var b = await two(o, tab); r.push([groups(b), shown(b.box().tip), b.box().where.textContent]);
      var g = b.box().querySelector('.mkgs').children[0]; g.gt.click(); r.push([groups(b)[0].open, g.gt.getAttribute('aria-expanded')]); g.gt.click(); r.push(groups(b)[0].open);
      o.ls['wd.mark'] = o.ls['wd.mark'].replace('"note":""', '"note":"첫 줄 메모"'); b.win.doc.fire('storage', {key: 'wd.mark'}); r.push(groups(b)[0].word);
      return r;
    """)
    assert got[0] == [[{"name": "이슈", "no": "이 화면 · 자리 1", "word": "", "head": False, "open": True, "go": False, "rows": 1}], True]
    assert got[1] == [[{"name": "이슈", "no": "자리 1", "word": "「고칠 줄」", "head": True, "open": False, "go": True, "rows": 1},
                       {"name": "머지 큐", "no": "이 화면 · 자리 2", "word": "", "head": True, "open": True, "go": False, "rows": 1}], False, "화면 2곳 · 자리 2곳"]
    assert got[2:] == [[True, "true"], False, "첫 줄 메모"]


def test_go_folds_the_box_and_the_next_document_scrolls_to_the_place():
    got = _look(r"""
      var o = world(), tab = {}, b = await two(o, tab), r = {}, seen = [];
      b.box().querySelector('.mkgs').children[0].go.click(); r.went = [b.went, b.open(), chipText(b), o.mark().cur]; o.leave(b);
      El.prototype.scrollIntoView = function(x){ seen.push([this.textContent, x.block]); };
      function again(){ var w = boot2({world: o, tab: tab, path: '/issues'}), row = new El('DIV'); row.innerText = row.textContent = '고칠 줄'; w.body.appendChild(row);
        w.doc.querySelector = function(s){ return this.qs[s] || (/row/.test(s) ? row : null); }; return w; }
      var c = again(); await c.cfg('off'); r.come = [seen.slice(), c.open(), frames(c)]; o.leave(c);
      var d = again(); await d.cfg('off'); r.once = seen.length;
      return r;
    """)
    assert got["went"] == [[["assign", "/issues", 0]], False, "쓰는 마크 · 자리 2곳", 1]
    assert got["come"] == [[["고칠 줄", "center"]], False, ["1"]] and got["once"] == 1


def test_go_in_the_big_view_when_the_place_is_on_another_screen():
    got = _look(r"""
      var o = world(), tab = {}, b = await two(o, tab, 'crop'); await settle();
      function view(){ return b.body.children.filter(function(c){ return /mkview/.test(c.className); })[0]; }
      function open(i){ b.box().querySelector('.mkgs').children[i].ol.children[0].querySelector('.mkth').click(); }
      open(1); var mine = view().querySelector('.mkgo'); b.esc(); open(0); var go = view().querySelector('.mkgo'), r = [mine, texts(go)]; go.click(); r.push(b.went[0][1], view() || null, b.open());
      return r;
    """)
    assert got == [None, "「이슈」 화면으로 가기", "/issues", None, False]


def test_next_day_question_comes_once():
    """날이 바뀌고 처음 연 화면에서 한 번 — 10초 뒤 표지로 돌아가고, 같은 날 다음 화면에서는 안 묻는다."""
    got = _look(r"""
      var o = world(), tab = {}, a = boot2({world: o, tab: tab}), r = []; await a.cfg('off'); a.on(); a.click(); a.memo('어제 글'); o.leave(a);
      clock(24 * 3600000);
      var b = boot2({world: o, tab: tab, path: '/merge'}); await b.cfg('off'); r.push([b.hint().replace(/\d\d:\d\d/, '시각'), b.bars(), b.chip()]);
      tick(b, 10000); r.push([b.bar(), chipText(b)]); o.leave(b);
      var c = boot2({world: o, tab: tab, path: '/merge'}); await c.cfg('off'); r.push([c.bar(), chipText(c)]); o.leave(c);
      clock(24 * 3600000); var d = boot2({world: o, tab: tab, path: '/merge'}); await d.cfg('off'); r.push(/^\d\d-\d\d \d\d:\d\d 에/.test(d.hint())); d.bar().children[1].click(); r.push([d.open(), d.box().querySelector('.markmemo').value]);
      return r;
    """)
    chip = "쓰는 마크 · 자리 1곳 · 1일 전"
    assert got == [["어제 시각 에 쓰던 마크가 남아 있다 — 자리 1곳", ["이어 쓰기", "버리기"], None], [None, chip], [None, chip], True, [True, "어제 글"]]


def test_next_day_question_discards():
    got = _look(r"""
      var o = world(), tab = {}, a = boot2({world: o, tab: tab}); await a.cfg('off'); a.on(); a.click(); a.memo('어제 글'); o.leave(a); clock(24 * 3600000);
      var b = boot2({world: o, tab: tab, path: '/merge'}); await b.cfg('off'); b.bar().children[2].click();
      return [o.mark(), b.hint(), b.bars()];
    """)
    assert got == [None, "마크를 버렸다 — 자리 1곳과 메모", ["되돌리기"]]


def test_screen_send_window_can_revive_a_dropped_mark():
    """버린 지 하루 안이고 쓰는 마크가 없을 때만 화면 보내기 창에 되살리기 글이 간다."""
    got = _look(r"""
      var o = world(), a = boot2({world: o}), m = a.win.wdMark, r = []; await a.cfg('off'); r.push([m.using(), m.dropped()]);
      a.on(); a.click(); a.memo('되살릴 글'); r.push([m.using(), m.dropped()]); a.press(2); r.push([m.using(), m.dropped().replace(/\d\d:\d\d/, '시각')]);
      clock(3600000); a.win.doc.fire('focus'); r.push([a.bar(), m.dropped() !== '']); m.undoDrop(); r.push([a.open(), a.box().querySelector('.markmemo').value, m.using(), m.dropped()]);
      a.press(2); clock(25 * 3600000); r.push(m.dropped());
      return r;
    """)
    assert got == [[False, ""], [True, ""], [False, "자리 1곳 · 시각 에 버렸다"], [None, True], [True, "되살릴 글", True, ""], ""]


def test_blocked_storage_says_send_before_moving():
    got = _look(r"""
      async function lines(o, win){ var a = boot2({world: o, win: win}); await a.cfg('off'); a.on(); a.click(); return [shown(a.box().warn), texts(a.box().warn).replace('report_problem', ''), shown(a.box().tip), a.box().tip.textContent]; }
      var bad = {getItem: function(){ return null; }, setItem: function(){ throw new Error('막힘'); }, removeItem: function(){}};
      return [await lines(world(), {}), await lines(null, {localStorage: bad, sessionStorage: bad})];
    """)
    warn, tip = "이 브라우저에는 마크를 둘 수 없다 — 화면을 옮기기 전에 담아라", "다른 화면으로 가도 이 마크가 따라간다"
    assert got == [[False, warn, True, tip], [True, warn, False, tip]]


def test_sending_to_the_session_tells_how_many_places_come_along():
    got = _look(r"""
      var o = world(), tab = {}, r = [];
      function live(w){ var root = new El('DIV'); root.dataset.iid = '7'; root.dataset.live = '1'; w.doc.ids.sessionchat = root; }
      function line(w){ var e = w.box().querySelector('.mkoth'), b = w.box().toS; return [shown(e) && e.textContent, !b.hidden && b.textContent]; }
      var b = await two(o, tab); r.push(line(b)); b.box().fold.click(); o.leave(b);
      var c = boot2({world: o, tab: tab, path: '/issues/7/talk'}); live(c); await c.cfg('off', 12); c.go(); r.push(line(c)); c.more(); c.click(); r.push(line(c));
      c.press(1); r.push([c.sent().url, c.sent().payload.places.length]);
      return r;
    """)
    said = ["#7 세션에 보내면 다른 화면의 자리 2곳도 함께 간다", "#7 세션에 보내기"]
    assert got == [[False, False], said, said, ["/issues/7/sessionchat/mark", 3]]


def test_a_place_that_is_gone_says_so_after_looking_again():
    """화면이 바뀌어 못 찾은 자리 — 늦게 그려지는 화면일 수 있어 두 번 더 찾은 뒤에 말한다."""
    got = _look(r"""
      var o = world(), tab = {}, a = boot2({world: o, tab: tab}), r = []; await a.cfg('off'); a.on(); a.click(); a.memo('글'); o.leave(a);
      var b = boot2({world: o, tab: tab}); await b.cfg('off'); b.go();
      function line(){ var e = b.box().querySelector('.mkps'); return [e.textContent, /lost/.test(e.className), frames(b)]; }
      r.push(line()); tick(b, 800); tick(b, 800); r.push(line());
      var row = new El('DIV'); row.innerText = row.textContent = '고칠 줄'; b.doc.querySelector = function(s){ return this.qs[s] || (/row/.test(s) ? row : null); }; tick(b, 800); r.push(line());
      return r;
    """)
    assert got == [["「고칠 줄」", False, []], ["화면이 바뀌어 틀을 못 세운다 — 그림은 찍은 때 그대로다", True, []], ["「고칠 줄」", False, ["1"]]]


def test_frame_leaves_with_its_issue_panel_and_comes_back():
    """이슈 목록에서 상세 판이 다른 이슈로 바뀌면 앞 이슈의 틀이 걷히고, 그 이슈를 다시 열면 돌아온다."""
    got = _look(r"""
      var dom = null; function MO(f){ this.f = f; this.observe = function(t){ if (t.tagName === 'BODY') dom = f; }; this.disconnect = function(){}; }
      var o = world(), a = boot2({world: o, win: {MutationObserver: MO}}), aside = new El('ASIDE'), r = []; aside.attrs['data-pane'] = 'detail'; a.body.appendChild(aside);
      function panel(id, live){ var pn = new El('DIV'), row = new El('DIV'); pn.attrs['data-panel'] = id; row.className = 'row'; row.innerText = row.textContent = id + ' 의 글'; pn.appendChild(row); aside.children = []; aside.appendChild(pn);
        a.doc.qs['[data-pane=detail] [data-panel]'] = pn; a.doc.querySelector = function(s){ return this.qs[s] || (s.indexOf('data-panel="' + id + '"') > 0 ? row : null); }; return row; }
      function swap(id, old){ if (old) Object.defineProperty(old, 'isConnected', {value: false}); var n = panel(id); dom(); tick(a, 120); return n; }
      await a.cfg('off'); var one = panel('3'); a.on(); a.target = one; a.click(); a.memo('판의 글'); r.push([o.mark().screens[0].key, frames(a)]);
      var two = swap('5', one); r.push(frames(a)); swap('3', two); r.push(frames(a));
      return r;
    """)
    assert got == [["/issues#sel=issue-3", ["1"]], [], ["1"]]


def test_rows_with_repeated_text_are_told_apart_by_the_row():
    """「3분」처럼 행마다 같은 글은 그 행의 열쇠로, 열쇠가 없으면 가장 긴 글로 가른다 — 줄이 밀려도 고른 이슈의 행에 선다.
    제목보다 긴 안내 글이 행마다 되풀이되면(「시작 전」 구획) 글로는 못 가른다."""
    got = _look(r"""
      async function back(titles, keys){
        var o = world(), tab = {}; function list(w, names){
          var rows = names.map(function(t, i){ var li = new El('LI'), e = new El('SPAN'); e.className = 'row'; e.innerText = e.textContent = '3분'; li.title0 = keys ? '행마다 같은 긴 안내 글' : t; if (keys) li.setAttribute('data-key', t); li.appendChild(e); w.body.appendChild(li);
            e.closest = function(s){ return /^li,/.test(s) ? li : null; }; e.getBoundingClientRect = function(){ return {left: 10, top: 100 * i, width: 100, height: 30, right: 110, bottom: 100 * i + 30}; }; return e; });
          w.doc.createTreeWalker = function(li){ var l = [li.title0, '3분'], i = -1; return {nextNode: function(){ if (++i >= l.length) return false; this.currentNode = {nodeValue: l[i], parentElement: li}; return true; }}; };
          w.doc.querySelector = function(s){ return this.qs[s] || (/nth-child/.test(s) || /row/.test(s) ? rows[0] : null); }; w.doc.querySelectorAll = function(){ return rows; }; return rows; }
        var a = boot2({world: o, tab: tab}), rows = list(a, ['첫 이슈의 긴 제목', '둘째 이슈의 긴 제목']); await a.cfg('off'); a.on(); a.target = rows[0]; a.click(); var key = o.mark().places[0].ar.row; o.leave(a);
        var b = boot2({world: o, tab: tab}); list(b, titles); await b.cfg('off');
        var l = b.body.children.filter(function(c){ return /mklayer/.test(c.className); })[0]; return [key, l.children.map(function(f){ return f.style.top; })];
      }
      return [await back(['첫 이슈의 긴 제목', '둘째 이슈의 긴 제목']), await back(['새 이슈', '첫 이슈의 긴 제목', '둘째 이슈의 긴 제목']), await back(['새 이슈', '둘째 이슈의 긴 제목']),
              await back(['새 이슈', '첫 이슈의 긴 제목', '둘째 이슈의 긴 제목'], 1)];
    """)
    assert got == [["첫 이슈의 긴 제목", ["0px"]], ["첫 이슈의 긴 제목", ["100px"]], ["첫 이슈의 긴 제목", []], ["첫 이슈의 긴 제목", ["100px"]]]
