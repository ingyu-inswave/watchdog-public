"""화면 마킹 한 마크에 자리 여럿(이슈 #20485 판 2) — `web/mark.js` 계약을 node 가짜 브라우저로 잰다.

보내는 칸(`places`·그림 칸 `pic<n>`)·자리 상한·화면 묶임·키보드 고르기·빼기와 되돌리기·버리기와 되돌리기·굽기 상한·끌기와 누름·손잡이
방향키·Esc 층. 가짜 브라우저는 `tests/test_sessionchat_mark.py` 의 `_MARK_HARNESS` 의 El 을 쓰고, 창(window)에 굽기(`wdBake`)·손맛 값
(`esqFeel`)·키 바탕(`_kb0`)을 갈아 끼울 수 있게 `boot2` 를 따로 둔다. 실제 화면은 `tests/live/mark-multi.mjs` 가 잰다."""
import json

import ui
from test_sessionchat_js import _node
from test_sessionchat_mark import _MARK_HARNESS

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
  var doc = {readyState: 'complete', body: body, documentElement: html, listeners: {}, ids: {}, qs: {'.topmark': tog},
    querySelector: function(s){ return this.qs[s] || null; },
    getElementById: function(id){ return this.ids[id] || null; },
    addEventListener: El.prototype.addEventListener,
    createElement: function(t){ var e = new El(t.toUpperCase()); return t === 'canvas' ? canvas(e) : e; },
    elementFromPoint: function(){ return W.target; }};
  Object.defineProperty(doc, 'activeElement', {get: function(){ return FOCUS || body; }});
  function el(cls, text){ var e = new El('DIV'); e.className = cls; e.innerText = text; body.appendChild(e); return e; }
  W.target = el('row', '고칠 줄'); W.other = el('cell', '키보드 칸');
  var win = {innerWidth: 1600, innerHeight: 900, scrollX: 0, scrollY: 0,
    esqFeel: {K: {slop: 8, undo: 10000, shot: 5000, mkMin: 8, mkStep: 8}, phone: function(){ return !!o.phone; }}};
  if (o.kb0) win._kb0 = {takeEsc: function(e){ if (e.defaultPrevented) return false; e.preventDefault(); return true; },
                         giveBack: function(l, a, b){ (a || b).focus(); }};
  if (o.bake !== false) win.wdBake = function(){ W.bakes++; return o.bake === 'hang' ? new Promise(function(){}) :
    Promise.resolve({blob: new Blob(['b']), url: '', w: 1600, h: 900}); };
  function fetch(url, opt){ return new Promise(function(res){ W.calls.push({url: url, o: opt || {}, res: res}); }); }
  W.reply = function(c, status, obj){ c.res({ok: status >= 200 && status < 300, status: status, json: function(){ return Promise.resolve(obj); }}); };
  W.loc = {pathname: o.path || '/issues', search: ''};
  W.doc = doc; W.body = body; W.tog = tog; W.win = win;
  W.box = function(){ return body.children.filter(function(c){ return /markbox/.test(c.className); })[0] || null; };
  W.bar = function(){ return body.children.filter(function(c){ return /markbar/.test(c.className); })[0] || null; };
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
  W.memo = function(t){ W.box().querySelector('.markmemo').value = t; };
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
  W.esc = function(){ return W.fire('keydown', {key: 'Escape'}); };
  return W;
}
"""


def _run(scenario):
    return _node(f"var SRC = {json.dumps(ui.MARK_JS)};\n" + _MARK_HARNESS + _BOOT2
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
    assert got["names"] == ["token", "payload", "pic1", "pic2"] and got["files"] == ["pic1.jpg", "pic2.jpg"]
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


def test_other_screen_is_refused():
    got = _run(r"""
      var w = boot2({path: '/issues'}); await w.cfg('off');
      w.on(); w.click(); w.more(); w.loc.pathname = '/inbox'; w.click(w.other);
      var hint = w.hint(); w.loc.pathname = '/issues';
      w.fire('keydown', {key: 'Escape'});              // 자리 더하기 → 메모로
      w.memo('여기'); w.save();
      return [hint, w.sent().payload.places.length];
    """)
    assert got == ["다른 화면이다 — 이 마크를 담은 뒤 새 마크로", 1]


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
      w.box().querySelector('.btns').children[2].click(); w.click(w.other);    // 버린 뒤 새로 고르면 새 마크
      r.push(w.bars().indexOf('되돌리기'), w.box().querySelector('.markmemo').value);
      return r;
    """)
    assert got[:3] == [True, "마크를 버렸다 — 자리 1곳과 메모", ["되돌리기", "끄기"]]
    assert got[3:] == [True, "버릴 뻔", -1, ""]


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
    """크게 보기 → 자리 더하기 → 메모 칸 → 마킹. `_kb0` 가 있으면 takeEsc·giveBack, 없는 별도 창도 Esc 한 번에 한 층."""
    got = _run(r"""
      async function walk(o){
        var w = boot2(o), r = []; await w.cfg('crop'); w.on(); w.click(); await flush(); await flush(); await flush();
        w.memo('층');
        var th = w.box().querySelector('.mkth'); th.click();
        var view = w.body.children.filter(function(c){ return /mkview/.test(c.className); })[0];
        r.push(!!view);
        w.esc(); r.push(w.body.children.some(function(c){ return /mkview/.test(c.className); }), FOCUS === th);
        w.more(); var e = w.esc(); r.push(e.defaultPrevented, w.box().classList.contains('mkaway'), FOCUS === w.box().querySelector('.mkadd'));
        w.esc(); r.push(w.box() === null, w.hint());
        w.esc(); r.push(w.bar() === null);
        return r;
      }
      return [await walk({kb0: true}), await walk({})];
    """)
    for r in got:
        assert r == [True, False, True, True, False, True, True, "마크를 버렸다 — 자리 1곳과 메모", True], r
