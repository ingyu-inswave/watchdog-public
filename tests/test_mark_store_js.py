"""쓰는 마크의 브라우저 저장(이슈 #20568 판 1) — `web/mark_store.js` 의 `window.wdMarkStore` 계약을 node 가짜 브라우저로 잰다.

같은 출처의 문서 여럿(셸 안 칸들, 브라우저 창들)이 저장 하나를 나눠 쓴다. `origin()` 이 그 출처이고 `o.open()` 이 문서 하나다. 글과 좌표는
가짜 `localStorage`(다른 문서에만 `storage` 이벤트), 그림은 가짜 `indexedDB`(요청이 비동기로 끝나고 쓰기끼리 차례를 지킨다)에 든다.
시계(`o.now`)와 타이머(`o.tick`)는 손으로 돌린다. 계약의 정본은 `plans/2026-12-21-cross-mark-20568-p1-plan.md` 「계약 2」다."""
import json

import ui
from test_sessionchat_js import _node

_FAKE = r"""
var HOUR = 3600e3;
function flush(){ return new Promise(function(r){ var n = 60; (function go(){ if (n--) setImmediate(go); else r(); })(); }); }
function origin(){
  var o = {now: 1000 * HOUR, ls: {}, docs: [], pics: {}, writes: 0, full: false, idb: 'ok', timers: [], lock: Promise.resolve(), hold: null};
  /* ── indexedDB: 요청은 하나씩 비동기로 끝나고, 트랜잭션은 앞 것이 끝난 뒤 돈다 */
  function Tx(mode){
    var tx = {q: [], dead: false}, log = [];
    function req(f){ var r = {}; tx.q.push({r: r, f: f}); return r; }
    tx.objectStore = function(){ return {
      put: function(v, k){ if (o.idb === 'clone') throw new Error('DataCloneError'); return req(function(){ if (o.idb === 'quota') tx.dead = true; else log.push([k, v]); }); },
      get: function(k){ return req(function(){ return o.pics[k]; }); },
      getAllKeys: function(){ return req(function(){ return Object.keys(o.pics).sort(); }); },
      'delete': function(k){ return req(function(){ log.push([k]); }); }
    }; };
    async function run(){
      while (tx.q.length && !tx.dead) {
        await new Promise(setImmediate);
        var x = tx.q.shift(); x.r.result = x.f();
        if (x.r.onsuccess) x.r.onsuccess({target: x.r});
      }
      if (tx.dead) { if (tx.onabort) tx.onabort(); return; }
      log.forEach(function(w){ if (w.length > 1) o.pics[w[0]] = w[1]; else delete o.pics[w[0]]; });
      if (tx.oncomplete) tx.oncomplete();
    }
    o.lock = o.lock.then(function(){ return o.hold; }).then(run);
    return tx;
  }
  var idb = {open: function(name, ver){
    o.db = name + ' ' + ver;
    if (o.idb === 'throw') throw new Error('SecurityError');
    var rq = {};
    if (o.idb === 'hang') return rq;
    setImmediate(function(){
      if (o.idb === 'error') { if (rq.onerror) rq.onerror({preventDefault: function(){}}); return; }
      rq.result = {objectStoreNames: {contains: function(){ return !!o.made; }}, createObjectStore: function(n){ o.made = n; },
                   transaction: function(n, mode){ return Tx(mode); }, close: function(){}};
      if (!o.made && rq.onupgradeneeded) rq.onupgradeneeded({});
      if (rq.onsuccess) rq.onsuccess({});
    });
    return rq;
  }};
  o.open = function(opt){
    opt = opt || {};
    var d = {lis: {}, dl: {}, frozen: false};
    var ls = {
      getItem: function(k){ return k in o.ls ? o.ls[k] : null; },
      setItem: function(k, v){
        if (o.full) throw new Error('QuotaExceededError');
        v = String(v); if (o.ls[k] === v) return;
        o.ls[k] = v; o.writes++; tell(k);
      },
      removeItem: function(k){ if (k in o.ls) { delete o.ls[k]; tell(k); } }
    };
    function tell(k){ o.docs.forEach(function(x){ if (x !== d && !x.frozen) x.fire('storage', {key: k}); }); }
    var win = {addEventListener: function(t, f){ (d.lis[t] = d.lis[t] || []).push(f); }};
    if (opt.base) win.WD_BASE = opt.base;
    Object.defineProperty(win, 'localStorage', {get: function(){ if (opt.ls === false) throw new Error('SecurityError'); return ls; }});
    Object.defineProperty(win, 'indexedDB', {get: function(){ if (opt.idb === 'getter') throw new Error('SecurityError'); return opt.idb === false ? undefined : idb; }});
    var doc = {visibilityState: 'visible', addEventListener: function(t, f){ (d.dl[t] = d.dl[t] || []).push(f); }};
    d.fire = function(t, e){ (d.lis[t] || []).forEach(function(f){ f(e || {}); }); };
    d.show = function(){ (d.dl.visibilitychange || []).forEach(function(f){ f({}); }); };
    d.win = win;
    d.load = function(){ new Function('window', 'document', 'setTimeout', 'clearTimeout', 'Date', SRC)(win, doc,
      function(f, ms){ var t = {f: f, at: o.now + ms}; o.timers.push(t); return t; },
      function(t){ o.timers = o.timers.filter(function(x){ return x !== t; }); }, {now: function(){ return o.now; }}); };
    d.load(); d.S = win.wdMarkStore; o.docs.push(d);
    return d;
  };
  o.tick = async function(ms){ o.now += ms; var due = o.timers.filter(function(t){ return t.at <= o.now; });
    o.timers = o.timers.filter(function(t){ return t.at > o.now; }); due.forEach(function(t){ t.f(); }); await flush(); };
  o.raw = function(base){ var r = o.ls['wd.mark' + (base || '')]; return r == null ? null : JSON.parse(r); };
  return o;
}
/* 작업 3 이 할 일 그대로 — 자리를 먼저 적는다 */
function pick(S, said){ return S.update(function(s){ var m = s.mark || (s.mark = S.blank()); m.seq++; m.places.push({n: m.seq, said: said || '', pic: 'wait', own: S.me}); return m.seq; }); }
function ns(S){ var m = S.get(); return m && m.places.map(function(p){ return p.n; }); }
function text(b){ return b ? b.text() : Promise.resolve(null); }
function pic(t){ return new Blob([t]); }
"""


def _run(scenario):
    return _node(f"var SRC = {json.dumps(ui.MARK_STORE_JS)};\n" + _FAKE + "(async function(){\n" + scenario
                 + "\n})().then(function(r){ console.log(JSON.stringify(r)); }, function(e){"
                   " console.error(e && e.stack || e); process.exit(3); });")


# ── 싣는 자리 ─────────────────────────────────────────────────────────────

def test_store_loads_right_before_mark_js():
    parts = ui.SHELL_JS_PARTS
    assert parts.index(ui.MARK_STORE_JS) + 1 == parts.index(ui.MARK_JS)
    assert ui.MARK_STORE_JS + "\n;\n" + ui.MARK_JS in ui.mark_float("n0")
    assert "</" not in ui.MARK_STORE_JS              # 별도 창에 인라인으로 실린다


def test_loading_writes_nothing_and_twice_is_once():
    """실리는 것만으로 저장을 건드리지 않는다(모든 화면이 싣는다). 두 번 실려도 듣는 귀는 하나다."""
    assert _run("""
      var o = origin(), d = o.open(), first = d.S; d.load();
      return [o.writes, o.ls, d.win.wdMarkStore === first, d.lis.storage.length];
    """) == [0, {}, True, 1]


# ── 글과 좌표 ─────────────────────────────────────────────────────────────

def test_blank_has_the_contract_shape():
    got = _run("""
      var o = origin(), S = o.open().S, a = S.blank(), b = S.blank(), id = a.id; delete a.id;
      return {a: a, now: o.now, differ: id !== b.id, ok: typeof id === 'string' && id.length > 8 && id.indexOf('|') < 0, stored: S.get()};
    """)
    assert got["a"] == {"t0": got["now"], "t": got["now"], "seq": 0, "memo": "", "cur": 0, "screens": [], "places": [], "send": 0, "box": ""}
    assert got["differ"] and got["ok"] and got["stored"] is None


def test_update_writes_returns_and_stamps():
    got = _run("""
      var o = origin(), S = o.open().S, r = pick(S, '첫 자리'), t1 = S.get().t; o.now += 5000;
      S.update(function(s){ s.mark.memo = '좁다'; });
      return {r: r, ok: S.ok(), t1: t1, t: S.get().t, t0: S.get().t0, raw: o.raw(), keys: Object.keys(o.ls)};
    """)
    assert got["r"] == 1 and got["ok"] is True and got["keys"] == ["wd.mark"]
    assert got["t"] == got["t1"] + 5000 and got["t0"] == got["t1"]
    assert got["raw"]["v"] == 1 and got["raw"]["mark"]["memo"] == "좁다" and got["raw"]["drop"] is None and got["raw"]["asked"] == ""


def test_update_that_changes_nothing_writes_nothing():
    """`on` 안에서 `update` 를 불러도 두 문서가 서로를 끝없이 깨우지 않는다."""
    assert _run("""
      var o = origin(), a = o.open(), b = o.open(), hits = 0;
      b.S.on(function(){ hits++; b.S.update(function(){}); }); a.S.on(function(){ hits += 100; });
      pick(a.S); o.now += 9; var w = o.writes; a.S.update(function(s){ return 1; });
      return [w, o.writes, hits];
    """) == [1, 1, 1]


def test_update_error_leaves_the_store_alone():
    assert _run("""
      var o = origin(), S = o.open().S, hit = ''; pick(S);
      try { S.update(function(s){ s.mark.places = []; throw new Error('x'); }); } catch (e) { hit = e.message; }
      return [hit, ns(S)];
    """) == ["x", [1]]


def test_get_is_a_deep_copy():
    assert _run("""
      var o = origin(), S = o.open().S, none = S.get(); pick(S); S.get().places.push(9); S.get().places[0].said = 'x';
      return [none, ns(S), S.get().places[0].said];
    """) == [None, [1], ""]


def test_two_documents_never_share_a_number():
    assert _run("""
      var o = origin(), a = o.open(), b = o.open(), got = [];
      for (var i = 0; i < 3; i++) { got.push(pick(a.S)); got.push(pick(b.S)); }
      a.S.update(function(s){ s.mark.places.pop(); }); got.push(pick(b.S));
      return [got, ns(a.S), a.S.me !== b.S.me, a.S.get().places.map(function(p){ return p.own === a.S.me; })];
    """) == [[1, 2, 3, 4, 5, 6, 7], [1, 2, 3, 4, 5, 7], True, [True, False, True, False, True, False]]


def test_other_base_path_is_another_store():
    assert _run("""
      var o = origin(), a = o.open(), b = o.open({base: '/watchdog'}), hits = 0; b.S.on(function(){ hits++; });
      pick(a.S); await a.S.putPic(a.S.get().id, 1, pic('a')); var none = b.S.get(); pick(b.S); pick(b.S);
      await b.S.putPic(b.S.get().id, 1, pic('b'));
      a.S.clear(); await flush();
      return [none, hits, ns(a.S), ns(b.S), Object.keys(o.ls).sort(), Object.keys(o.pics).map(function(k){ return k.split('|')[0]; })];
    """) == [None, 0, None, [1, 2], ["wd.mark", "wd.mark/watchdog"], ["/watchdog"]]


def test_broken_or_foreign_values_read_as_empty():
    got = _run("""
      var out = [];
      ['{oops', 'null', '7', '[]', '{"v":2,"mark":{"id":"x","places":[],"screens":[]}}', '{"v":1,"mark":{"id":3},"drop":{"mark":null,"t":1},"asked":5}'].forEach(function(raw){
        var o = origin(); o.ls['wd.mark'] = raw; var S = o.open().S;
        out.push([S.get(), S.dropped(), S.undrop(), S.discard(), S.asked('2026-12-21'), pick(S), ns(S)]);
      });
      return out;
    """)
    assert got == [[None, None, False, False, False, 1, [1]]] * 6


# ── 버리기·되돌리기·담은 뒤 ───────────────────────────────────────────────

def test_discard_and_undrop():
    got = _run("""
      var o = origin(), a = o.open(), b = o.open(); pick(a.S); var id = a.S.get().id;
      a.S.update(function(s){ s.mark.box = a.S.me; });
      await a.S.putPic(id, 1, pic('one'));
      var r = [a.S.discard(), a.S.get(), b.S.dropped().mark.id === id, b.S.dropped().t === o.now, await text(await b.S.getPic(id, 1))];
      return r.concat([b.S.undrop(), ns(a.S), a.S.get().box, a.S.dropped(), b.S.undrop(), a.S.discard(), a.S.discard(), a.S.dropped().mark.id === id]);
    """)
    assert got == [True, None, True, True, "one", True, [1], "", None, False, True, False, True]


def test_undrop_does_not_replace_a_mark_in_use():
    assert _run("""
      var o = origin(), S = o.open().S; pick(S, '옛'); S.discard(); pick(S, '새');
      return [S.undrop(), S.get().places[0].said, S.dropped().mark.places[0].said];
    """) == [False, "새", "옛"]


def test_second_discard_removes_the_first_marks_pictures():
    assert _run("""
      var o = origin(), S = o.open().S; pick(S); var a = S.get().id; await S.putPic(a, 1, pic('a')); S.discard();
      pick(S); var b = S.get().id; await S.putPic(b, 1, pic('b')); S.discard(); await flush();
      return [await S.getPic(a, 1), await text(await S.getPic(b, 1)), Object.keys(o.pics).length];
    """) == [None, "b", 1]


def test_drop_expires_after_24_hours():
    assert _run("""
      var o = origin(), S = o.open().S; pick(S); await S.putPic(S.get().id, 1, pic('a')); S.discard();
      o.now += 24 * HOUR; var still = !!S.dropped(); o.now += 1; var gone = [S.dropped(), S.undrop()];
      o.open(); await o.tick(10000);
      return [still, gone, o.raw().drop, Object.keys(o.pics)];
    """) == [True, [None, False], None, []]


def test_clear_removes_mark_and_pictures_but_keeps_the_drop():
    assert _run("""
      var o = origin(), S = o.open().S; pick(S); var a = S.get().id; await S.putPic(a, 1, pic('a')); S.discard();
      pick(S); await S.putPic(S.get().id, 1, pic('b')); var r = S.clear(); await flush();
      return [r, S.get(), S.dropped().mark.id === a, Object.keys(o.pics).length, S.clear()];
    """) == [True, None, True, 1, False]


def test_clear_by_id_only_touches_the_sent_mark():
    """보내는 사이에 다른 창이 그 마크를 버리고 새 마크를 시작했다 — 새 마크는 남고, 보낸 마크는 되돌릴 수 없어야 한다(두 번 담긴다)."""
    assert _run("""
      var o = origin(), a = o.open(), b = o.open(); pick(a.S); var sent = a.S.get().id; await a.S.putPic(sent, 1, pic('a'));
      b.S.discard(); pick(b.S, '새'); await b.S.putPic(b.S.get().id, 1, pic('b'));
      var r = a.S.clear(sent); await flush();
      return [r, b.S.get().places[0].said, b.S.dropped(), Object.keys(o.pics).length, a.S.clear('없는 것')];
    """) == [True, "새", None, 1, False]


def test_asked_once_a_day():
    assert _run("""
      var o = origin(), a = o.open(), b = o.open();
      return [a.S.asked('2026-12-21'), b.S.asked('2026-12-21'), b.S.asked('2026-12-22'), a.S.asked('2026-12-22'), o.raw().asked, a.S.get()];
    """) == [False, True, False, True, "2026-12-22", None]


# ── 다른 문서의 변화 ──────────────────────────────────────────────────────

def test_on_hears_other_documents_only():
    assert _run("""
      var o = origin(), a = o.open(), b = o.open(), ha = 0, hb = 0; a.S.on(function(){ ha++; }); b.S.on(function(){ hb++; });
      pick(a.S); a.fire('storage', {key: 'other'}); b.fire('storage', {key: 'wd.markX'}); var one = [ha, hb];
      delete o.ls['wd.mark']; b.fire('storage', {key: null});
      return [one, [ha, hb]];
    """) == [[0, 1], [0, 2]]


def test_on_catches_up_after_the_page_was_frozen():
    """뒤로 가기로 되살아난 문서와 가려졌던 폰 앱은 storage 이벤트를 놓친다 — 다시 보일 때 값이 바뀌어 있으면 한 번 알린다."""
    assert _run("""
      var o = origin(), a = o.open(), b = o.open(), n = 0; b.S.on(function(){ n++; });
      b.show(); b.fire('pageshow', {}); var quiet = n;
      b.frozen = true; pick(a.S); pick(a.S); b.frozen = false; b.fire('pageshow', {persisted: true}); b.show(); var back = n;
      pick(b.S); b.show(); var own = n;
      b.frozen = true; pick(a.S); b.frozen = false; pick(b.S); b.show();
      return [quiet, back, own, n];
    """) == [0, 1, 1, 2]


# ── 저장이 막힌 브라우저 ──────────────────────────────────────────────────

def test_opaque_origin_runs_in_memory():
    assert _run("""
      var o = origin(); o.idb = 'throw'; var a = o.open({ls: false, idb: 'getter'}), c = o.open({ls: false}), S = a.S;
      var r = [S.ok(), pick(S), pick(S), ns(S), c.S.get(), S.asked('d'), S.asked('d')], id = S.get().id;
      r.push(await S.putPic(id, 1, pic('m')), await text(await S.getPic(id, 1)), S.discard(), S.get(), S.undrop(), ns(S), S.clear(), S.get(), await S.getPic(id, 1));
      await o.tick(10000);
      return r.concat([await c.S.getPic('x', 1), o.ls]);
    """) == [False, 1, 2, [1, 2], None, False, True, True, "m", True, None, True, [1, 2], True, None, None, None, {}]


def test_only_indexeddb_blocked_keeps_text():
    """글과 좌표는 저장되고 그림은 이 문서에서만 든다 — `ok()` 는 거짓이다."""
    got = _run("""
      var out = [];
      for (var how of ['none', 'throw', 'error', 'clone', 'quota']) {
        var o = origin(); if (how !== 'none') o.idb = how;
        var a = o.open(how === 'none' ? {idb: false} : {}), b = o.open(how === 'none' ? {idb: false} : {}); pick(a.S); var id = a.S.get().id;
        out.push([await a.S.putPic(id, 1, pic('p')), await text(await a.S.getPic(id, 1)), await b.S.getPic(id, 1), ns(b.S), a.S.ok()]);
      }
      return out;
    """)
    assert got == [[True, "p", None, [1], False]] * 5


def test_indexeddb_that_never_answers_does_not_hang_the_sender():
    assert _run("""
      var o = origin(); o.idb = 'hang'; var S = o.open().S; pick(S); var id = S.get().id, got = [];
      S.putPic(id, 1, pic('p')).then(function(v){ got.push(v); }); S.getPic(id, 2).then(function(v){ got.push(v); });
      await flush(); var before = got.length; await o.tick(6000);
      return [before, got.sort(), await text(await S.getPic(id, 1)), S.ok()];
    """) == [0, [None, True], "p", False]


def test_failed_reshoot_does_not_leave_the_old_picture_for_others():
    """다시 찍은 그림을 못 적으면 옛 그림도 지운다 — 다른 문서가 옛 그림을 새 자리의 것으로 보내지 않는다."""
    assert _run("""
      var o = origin(), a = o.open(), b = o.open(); pick(a.S); var id = a.S.get().id; await a.S.putPic(id, 1, pic('old'));
      o.idb = 'quota'; await a.S.putPic(id, 1, pic('new')); await flush(); o.idb = 'ok';
      return [await text(await a.S.getPic(id, 1)), await b.S.getPic(id, 1)];
    """) == ["new", None]


def test_full_storage_falls_back_and_recovers():
    assert _run("""
      var o = origin(), S = o.open().S; pick(S); o.full = true; var r = [pick(S), ns(S), S.ok(), o.raw().mark.places.length];
      S.update(function(s){ s.mark.memo = 'm'; }); r.push(S.get().memo); o.full = false; S.update(function(s){ s.mark.memo = 'mm'; });
      return r.concat([o.raw().mark.memo, o.raw().mark.places.length, S.ok()]);
    """) == [2, [1, 2], False, 1, "m", "mm", 2, True]


def test_full_from_the_start_still_reads():
    assert _run("""
      var o = origin(); pick(o.open().S); o.full = true; var b = o.open();
      return [b.S.ok(), ns(b.S)];
    """) == [False, [1]]


def test_shared_store_wins_over_the_memory_fallback():
    """꽉 차서 이 문서의 메모리로 물러난 사이 다른 문서가 마크를 담았다 — 담긴 마크가 이 문서에서 되살아나지 않는다."""
    assert _run("""
      var o = origin(), a = o.open(), b = o.open(); pick(a.S); o.full = true; pick(a.S); o.full = false; b.S.clear();
      return [a.S.get(), pick(a.S), ns(b.S)];
    """) == [None, 1, [1]]


# ── 그림 ──────────────────────────────────────────────────────────────────

def test_picture_goes_to_its_own_database_and_back():
    got = _run("""
      var o = origin(), a = o.open(), b = o.open({}); pick(a.S); var id = a.S.get().id;
      var r = [await b.S.getPic(id, 1), await a.S.putPic(id, 1, pic('one')), await text(await b.S.getPic(id, 1)), o.db, o.made, Object.keys(o.pics)[0] === '|' + id + '|1'];
      await b.S.delPic(id, 1);
      return r.concat([await a.S.getPic(id, 1), Object.keys(o.pics)]);
    """)
    assert got == [None, True, "one", "watchdog-mark 1", "pics", True, None, []]


def test_picture_without_a_registered_mark_is_refused():
    """차례는 자리 먼저, 그림 나중이다. 저장이 모르는 마크의 그림은 받지 않는다."""
    assert _run("""
      var o = origin(), S = o.open().S; return [await S.putPic('ghost', 1, pic('x')), o.pics];
    """) == [False, {}]


def test_bake_that_ends_after_discard_survives_undrop():
    assert _run("""
      var o = origin(), a = o.open(), b = o.open(); pick(a.S); var id = a.S.get().id; b.S.discard();
      var put = await a.S.putPic(id, 1, pic('late')), hit = a.S.place(id, 1, function(p, m){ p.pic = 'ok'; p.picT = 7; });
      b.S.undrop();
      return [put, hit, b.S.get().places[0].pic, b.S.get().places[0].picT, await text(await b.S.getPic(id, 1))];
    """) == [True, True, "ok", 7, "late"]


def test_bake_that_ends_after_clear_leaves_nothing():
    """굽는 중에 다른 문서가 담았거나, 버린 뒤 또 버렸다. 적는 도중에 임자가 사라져도 그림이 안 남는다."""
    assert _run("""
      var o = origin(), a = o.open(), b = o.open(); pick(a.S); var id = a.S.get().id; b.S.clear();
      var after = [await a.S.putPic(id, 1, pic('x')), a.S.place(id, 1, function(){})];
      pick(a.S); id = a.S.get().id; var go, w = o.writes; o.hold = new Promise(function(r){ go = r; });
      var p = a.S.putPic(id, 1, pic('y')); await flush(); b.S.clear(); o.hold = null; go(); var mid = await p; await flush();
      return [after, mid, Object.keys(o.pics)];
    """) == [[False, False], False, []]


def test_place_finds_the_mark_by_id_not_the_current_one():
    assert _run("""
      var o = origin(), S = o.open().S; pick(S, '옛'); var old = S.get().id; S.discard(); pick(S, '새');
      var r = [S.place(old, 1, function(p){ p.pic = 'ok'; }), S.place(old, 9, function(p){ p.pic = 'ok'; })];
      return r.concat([S.get().places[0].pic, S.dropped().mark.places[0].pic]);
    """) == [True, False, "wait", "ok"]


# ── 주인 없는 그림 치우기 ─────────────────────────────────────────────────

def test_sweep_removes_only_old_orphans_of_this_base():
    assert _run("""
      var o = origin(), S = o.open().S; pick(S); var a = S.get().id; await S.putPic(a, 1, pic('drop')); S.discard();
      pick(S); var b = S.get().id; await S.putPic(b, 1, pic('mark')); var old = o.now - HOUR;
      o.pics['|dead|1'] = {b: pic('x'), t: old}; o.pics['|weird|1'] = pic('x'); o.pics['/watchdog|dead|1'] = {b: pic('x'), t: old};
      o.open(); await o.tick(10000);
      return Object.keys(o.pics).map(function(k){ var p = k.split('|'); return p[0] + '|' + (p[1] === a ? 'drop' : p[1] === b ? 'mark' : p[1]); }).sort();
    """) == ["/watchdog|dead", "|drop", "|mark"]


def test_sweep_spares_a_picture_just_put_by_another_window():
    """다른 창(다른 프로세스)이 방금 적은 마크는 이 창의 `localStorage` 에 조금 늦게 보일 수 있다 — 갓 든 그림은 임자가 안 보여도 둔다."""
    assert _run("""
      var o = origin(); o.pics['|fresh|1'] = {b: pic('x'), t: o.now};
      o.open(); await o.tick(10000); var kept = Object.keys(o.pics); o.now += HOUR;
      o.open(); await o.tick(10000);
      return [kept, Object.keys(o.pics)];
    """) == [["|fresh|1"], []]


def test_sweep_reads_the_state_at_the_moment_it_deletes():
    """치우기가 시작된 뒤에 임자가 돌아왔다 — 시작할 때 본 값으로 지우지 않는다."""
    assert _run("""
      var o = origin(), a = o.open(); o.pics['|m1|1'] = {b: pic('x'), t: o.now - HOUR}; var go; o.hold = new Promise(function(r){ go = r; });
      await o.tick(10000);
      a.S.update(function(s){ s.mark = a.S.blank(); s.mark.id = 'm1'; }); o.hold = null; go(); await flush();
      return Object.keys(o.pics);
    """) == ["|m1|1"]


def test_sweep_stops_when_the_state_cannot_be_read():
    """저장을 못 읽거나 모르는 판의 값이면 임자가 누구인지 모른다 — 아무것도 안 지운다."""
    assert _run("""
      var out = [];
      for (var how of ['blocked', 'broken', 'v2']) {
        var o = origin(); o.pics['|x|1'] = {b: pic('x'), t: o.now - HOUR};
        if (how === 'broken') o.ls['wd.mark'] = '{oops'; if (how === 'v2') o.ls['wd.mark'] = '{"v":2}';
        o.open(how === 'blocked' ? {ls: false} : {}); await o.tick(10000); out.push(Object.keys(o.pics).length);
      }
      return out;
    """) == [1, 1, 1]
