"""web/draftsync.js — 쓰던 글을 기기 사이에 잇기(이슈 #20783). 앞쪽은 순수 규칙, 뒤쪽은 화면 둘을 가짜 서버(`talkdraft` 의 규칙을 옮긴 것)
하나에 묶고 가짜 시계로 돌린다. 진짜 서버와 브라우저는 `tests/live/draft-sync.mjs` 가 잰다."""
import json
import os
import pathlib
import re
import subprocess
import sys

import pytest

import test_sentact_js as sentact
import ui
from test_sessionchat_js import SRC, _node

PURE = "var window = {};\n" + ui.DRAFTSYNC_JS + "\nvar P = window.WDDraft.pure;\n"


def _pure(expr):
    return _node(PURE + f"console.log(JSON.stringify({expr}));")


F = '[{id:1},{id:"d0123456789abcdef"}]'


@pytest.mark.parametrize("base,mine,their,later,want", [
    ("{t:'가'}", "{t:'가'}", "{t:'가나',s:'m1'}", "true", ["가나", "m1", ""]),                 # 안 고쳤으면 저쪽
    ("{t:'가'}", "{t:'가다'}", "{t:'가'}", "false", ["가다", "", ""]),                          # 나만 고쳤다
    ("{t:'가'}", "{t:'가다'}", "{t:'가나'}", "true", ["가다", "", "가나"]),                     # 둘 다 — 나중에 친 쪽
    ("{t:'가'}", "{t:'가다'}", "{t:'가나'}", "false", ["가나", "", "가다"]),
    ("{t:'가'}", "{t:'가나다'}", "{t:'가나'}", "true", ["가나다", "", ""]),                     # 이긴 글이 품고 있다
    ("{t:'가'}", "{t:'가다'}", "{t:''}", "false", ["", "", "가다"]),                            # 끊긴 동안 고쳤는데 그 뒤에 저쪽이 보냈다
])
def test_merge_text(base, mine, their, later, want):
    got = _pure(f"(function(m){{ return [m.t, m.s, m.alt]; }})(P.merge({base}, {mine}, {their}, {later}))")
    assert got == want


def test_merge_files_keeps_adds_and_removals_of_both():
    assert _pure("P.ids(P.files([{id:1},{id:2}], [{id:2},{id:3}], [{id:1},{id:2},{id:4}]))") == ["2", "4", "3"]
    assert _pure(f"P.ids(P.files([], {F}, [{{id:1}}]))") == ["1", "d0123456789abcdef"]


@pytest.mark.parametrize("a,b,at,want", [("가나다", "가나라다", 1, 1), ("가나다", "가나라다", 3, 4), ("가나다", "가마다", 2, 2), ("가나다", "", 3, 0), ("가나다", "가나다라마", 3, 5), ("가나다", "가나다라마", 2, 2)])
def test_caret(a, b, at, want):
    assert _pure(f"P.caret({json.dumps(a)}, {json.dumps(b)}, {at})") == want


def test_alt_does_not_pile_up_while_both_type():
    """함께 치는 동안 같은 글이 조금씩 길어지며 여러 번 진다. 앞 토막이 쌓이지 않고 다른 글은 남는다."""
    assert _pure("P.joinAlt('먼저 진 글\\n\\n둘째', '둘째 글', '이긴 글')") == "먼저 진 글\n\n둘째 글"
    assert _pure("P.joinAlt('이미 품은 글', '품은', '이긴')") == "이미 품은 글"
    assert _pure("P.joinAlt('', '진 글', '이긴')") == "진 글"


# 가짜 시계·가짜 서버·화면. `run(ms)` 는 그동안의 타이머를 차례로 돌린다. 서버는 `talkdraft.write`·`_settle` 의 규칙이다
_WORLD = r"""
var clock = 1800000000000, tid = 0, timers = [], net = 40;
function FakeDate(){} FakeDate.now = function(){ return clock; };
function setT(f, ms){ timers.push({id: ++tid, at: clock + (ms || 0), f: f}); return tid; }
function clearT(id){ timers = timers.filter(function(t){ return t.id !== id; }); }
function flush(){ return new Promise(function(r){ setImmediate(function(){ setImmediate(r); }); }); }
async function run(ms){
  var end = clock + ms;
  for (;;) {
    await flush();
    var t = timers.filter(function(x){ return x.at <= end; }).sort(function(a, b){ return a.at - b.at || a.id - b.id; })[0];
    if (!t) break;
    clearT(t.id); clock = Math.max(clock, t.at); t.f();
  }
  clock = end; await flush();
}
var P, srv = {files: {}, up: {}, st: {rev: 0, k: '', t: '', s: '', f: [], alt: null, held: false, at: 0, kind: ''}, waits: [], log: [], keys: 0, spent: [], done: {}, went: []};
function bump(){ srv.st.rev = Math.max(srv.st.rev + 1, clock); srv.waits.splice(0).forEach(function(w){ w(); }); }
function view(){ var s = srv.st; return JSON.parse(JSON.stringify({rev: s.rev, k: s.k, t: s.t, s: s.s, f: s.f, kind: s.kind, alt: s.alt, held: s.held, up: ups(), ago: s.at ? clock - s.at : 0})); }
function ups(){
  var o = {};
  Object.keys(srv.up).forEach(function(k){ var e = srv.up[k], ago = clock - e.at, l = e.l.filter(function(x){ return x.why !== 'up' || ago <= 60000; }); if (l.length) o[k] = {kind: e.kind, l: l, ago: ago}; });
  return o;
}
function key(){ return ('0000000000000000000' + (++srv.keys).toString(16)).slice(-20); }
/* ── 보내기의 규칙(`talkdraft._Run`~`_emptied`) — 닿은 자리에서 한 번에 한다(겹쳐 쥐기와 기다림은 없다) ── */
function ally(r, scr){ return !!r.scr && r.scr === scr; }
function author(s){ return s.t.trim() && s.w ? [s.w.scr, s.w.pn] : null; }
function marks(s){ return (s.t.trim() ? [s.w] : Object.keys(s.fw || {}).map(function(i){ return s.fw[i]; })).filter(Boolean); }
/* 지금 글이 이 화면이 이 누름 앞에 쓴 것인가 · 누를 때 화면에 있던 것인가 · `w` 가 적은 것이 이 누름이 못 본 것인가 */
function wrote(s, r){ return marks(s).some(function(w){ return ally(r, w.scr) && w.pn < r.pn; }); }
function saw(s, r){ return !!r.scr && r.dv !== null && marks(s).some(function(w){ return w.rev <= r.dv && !(ally(r, w.scr) && w.pn >= r.pn); }); }
function after(w, r, rev, now){ return w && ally(r, w.scr) ? w.pn >= r.pn : (w ? w.rev : now) > rev; }
/* 글이 바뀐 뒤의 쓴 이와, 앞서 서 있던 글들의 임자(`_written`) */
function written(s, who, t){
  var a = author(s), old = a ? s.w : null, on = t.trim() && a && a[0] === who.scr && a[1] === who.pn;
  if (!on && old) s.past = (s.past || []).concat([[old.scr, old.pn, old.rev, who.rev]]);
  s.w = t.trim() ? who : null;
}
function spend(k, r, took, f, t, at){ srv.spent.push({k: k, dn: r.dn || '', at: at, scr: r.scr, took: took, f: f, pn: r.pn, told: 0, t: t}); }
/* 이 누름이 실은 초안 첨부 가운데 다른 누름으로 이미 나간 것 */
function leftOf(r){ return r.own.filter(function(i){ return srv.spent.some(function(x){ return x.dn && x.dn !== r.dn && x.f.indexOf(i) >= 0; }); }); }
function covers(x, r, left){ return !r.imgs.length && r.f.every(function(i){ return x.f.indexOf(i) >= 0 || (left || []).indexOf(i) >= 0; }) && x.t !== null && x.t === r.text; }
function unseen(x, r, left){ return r.dv !== null && x.dn && !ally(r, x.scr) && x.at > r.dv && covers(x, r, left); }
/* 이 누름의 글이나 첨부를 다른 화면이 가져간 줄들(`_mine`·`_took`) */
function tookBy(r){
  var l = srv.spent, born = function(k){ for (var i = 0; i < l.length; i++) if (l[i].k === k) return i; return l.length; }, mark = r.k ? born(r.k) : -1;
  var last = Math.max.apply(null, [0, srv.done[r.scr] || 0].concat(l.filter(function(x){ return x.dn && ally(r, x.scr); }).map(function(x){ return x.pn; })).filter(function(n){ return n < r.pn; }));
  return l.filter(function(x, at){
    if (ally(r, x.scr)) return false;
    var a = x.took, text = a && a[0] === r.scr && last <= a[1] && a[1] < r.pn && !(0 < x.told && x.told < r.pn) && mark < born(x.k);
    return text || mark < at && r.own.some(function(i){ return x.f.indexOf(i) >= 0; });
  });
}
/* 누를 때 본 판에 서 있던 글의 임자 */
function writer(s, r){
  var a = author(s);
  if (!r.k) return null;
  if (r.dv === null) return r.keys.indexOf(s.k) >= 0 ? a : null;
  var l = (s.past || []).concat(a ? [a.concat([s.w.rev, r.dv + 1])] : []).filter(function(x){ return x[2] <= r.dv && r.dv < x[3]; }).pop();
  return l ? [l[0], l[1]] : null;
}
function runOf(o){
  var f = (o.fids || []).map(String), dv = o.dv === undefined ? null : +o.dv;
  return {k: o.draft || '', dn: o.dn, scr: o.scr, pn: +o.pn, dv: dv, text: o.text.trim(), f: f, own: f.filter(function(i){ return /^d/.test(i); }), imgs: o.imgs || [], keys: o.draft ? [o.draft] : []};
}
/* 들일까(`_judge`·`_refusal`) → 거절의 답이나 null */
function taken(r){
  var s = srv.st, l = srv.spent, known = l.some(function(x){ return x.k === r.k; });
  if ((wrote(s, r) || saw(s, r)) && (!r.k || known)) r.keys.push(s.k);
  var a = writer(s, r), rows = l.filter(function(x){ return x.k === r.k; }), took = tookBy(r);
  var left = leftOf(r), gone = left.length && left.length === r.f.length && !r.text && !r.imgs.length;      /* 이미 나간 첨부뿐인 누름은 보낼 것이 없다 */
  var no = gone || took.length || a && !ally(r, a[0]) && a[1] < (srv.done[a[0]] || 0) || l.some(function(x){ return unseen(x, r, left); })
    || r.k && (rows.length && (!rows.some(function(x){ return ally(r, x.scr); }) || rows.some(function(x){ return x.dn && !ally(r, x.scr); })) || s.k && r.k !== s.k && !known);
  r.took = a;
  if (!no) return null;
  var same = !!gone || l.some(function(x){ return covers(x, r, left) && (took.indexOf(x) >= 0 || unseen(x, r, left) || x.k === r.k && (x.dn === r.dn || r.k && !ally(r, x.scr))); });
  took.forEach(function(x){ x.told = Math.max(x.told, r.pn); });
  return [409, {error: '이미 보냈다', spent: true, same: same}];
}
/* 말풍선이 새로 읽은 뒤에 묻는다(`again=1`) — 행이 있거나 이미 나간 글이면 참, 아니면 그 거절이나 null */
function asked(o){
  var r = runOf(o), no;
  if (srv.spent.some(function(x){ return x.dn && x.dn === r.dn; })) return {went: true};
  no = taken(r);
  return {went: !!no && no[1].same, no: no};
}
function deliver(o){
  var s = srv.st, r = runOf(o), no, at, text = r.text;
  if (srv.busy) return [409, {error: '보내는 중이다', busy: true}];
  if (srv.spent.some(function(x){ return x.dn && x.dn === r.dn; })) return [200, {ok: true}];
  no = taken(r);
  if (no) return no;
  /* 다른 누름으로 이미 나간 첨부는 그것만 빼고 받는다 */
  var left = leftOf(r), send = r.f.filter(function(i){ return left.indexOf(i) < 0; }), lost = send.filter(function(i){ return r.own.indexOf(i) >= 0 && !srv.files[i]; });
  if (lost.length) return [409, {error: '첨부가 없다', gone: lost}];
  srv.log.push(o.text); srv.went.push(send.map(function(i){ return srv.files[i] || i; }).concat(r.imgs));
  at = Math.max(s.rev + 1, clock);
  spend(r.k, r, r.took, send, text, at);
  srv.done[r.scr] = Math.max(srv.done[r.scr] || 0, r.pn);
  var hold = s.k && (r.keys.indexOf(s.k) >= 0 || wrote(s, r) || text && s.t.trim() === text), dv = r.dv === null ? r.k ? s.rev : 0 : r.dv, keep = s.t.trim() && after(s.w, r, dv, s.rev);
  /* 실은 첨부는 누구의 열쇠로든 나간 것이고, 안 실은 첨부는 남는다. 남은 글이 보낸 글과 같으면 다른 화면이 썼어도 비운다 — 같은 화면이 누른 뒤에 또 친 것만 남는다 */
  s.f = s.f.filter(function(x){ var i = String(x.id); return r.f.indexOf(i) < 0 || (r.own.indexOf(i) < 0 || left.indexOf(i) >= 0) && after(s.fw[i], r, dv, s.rev); });
  Object.keys(s.fw || {}).forEach(function(i){ if (P.ids(s.f).indexOf(i) < 0) delete s.fw[i]; });
  if (hold) {
    if (s.t.trim() === text && !(s.w && ally(r, s.w.scr) && s.w.pn >= r.pn)) keep = false;
    if (s.k !== r.k) spend(s.k, r, null, send, text, at);
    if (!keep) { written(s, {scr: r.scr, pn: r.pn, rev: at}, ''); s.t = ''; s.s = ''; s.at = 0; s.kind = ''; }
    s.k = key(); s.held = false;
  }
  /* 따로 둔 글에서 나간 글이 품은 토막을 던다 */
  if (s.alt) { var rest = s.alt.t.split(/\n\n+/).filter(function(x){ return x.trim() && text.indexOf(x.trim()) < 0; }).join('\n\n'); s.alt = rest ? {t: rest, kind: s.alt.kind} : null; }
  bump();                                            /* 비울 것이 없어도 — 다른 화면이 나간 것을 보고 누르는지를 판으로 안다 */
  return [200, {ok: true}];
}
/* 누른 뒤에 같은 것을 다시 실었다(못 가고 돌아왔다) — 누른 수만 올린다(`talkdraft._again`) */
function again(w, who){ return w && who.scr && w.scr === who.scr ? Object.assign({}, w, {pn: Math.max(w.pn, who.pn)}) : w; }
function write(d){
  var s = srv.st, done = srv.done[d.scr] || 0;
  if (d.f.length > 20) return [400, {error: '첨부가 많다'}];
  if (srv.rules) return [200, {held: 'rules', rev: s.rev, k: s.k}];
  var badT = d.t.indexOf('SECRET') >= 0, badA = !!(d.alt && d.alt.t.indexOf('SECRET') >= 0);
  if (d.pn < done) {
    if (s.t.trim() || s.f.length || s.alt && 'alt' in d && d.rev !== s.rev) return [409, {now: view()}];
    d = Object.assign({}, d, {t: '', s: '', f: [], rev: s.rev}); badT = false;
  }
  var held = badT || badA, t = held ? '' : d.t, alt = badA ? null : 'alt' in d ? d.alt : s.alt, who = {scr: d.scr, pn: d.pn, rev: Math.max(s.rev + 1, clock)};
  var gone = P.ids(d.f).filter(function(i){ return /^d/.test(i) && !srv.files[i]; });
  d.f = d.f.filter(function(x){ return gone.indexOf(String(x.id)) < 0; });
  var one = function(t, s1, f, a, h){ return JSON.stringify([t, s1, P.ids(f), a ? a.t : '', h]); }, same = one(t, held ? '' : d.s, d.f, alt, held) === one(s.t, s.s, s.f, s.alt, s.held);
  if (!same && d.rev !== s.rev) {
    if (badT && s.t.trim() && d.t.indexOf(s.t.trim()) >= 0) { s.t = s.s = ''; s.held = true; s.w = null; bump(); }
    return [409, {now: view()}];
  }
  var was = {t: s.t, f: P.ids(s.f)}, had = s.t.trim() || s.f.length, by = author(s), aside = alt && was.t.trim() && alt.t.indexOf(was.t.trim()) >= 0, fw = {};
  if (t !== s.t || held && !s.held) { s.at = clock - d.ago; s.kind = d.kind; }
  if (t !== s.t) written(s, who, t); else if (t.trim()) s.w = again(s.w, who);
  P.ids(d.f).forEach(function(i){ fw[i] = again((s.fw || {})[i], who) || who; });
  s.fw = fw;
  if (!same) {
    if (!s.alt || !alt || alt.t !== s.alt.t) s.alt = alt && alt.t.trim() ? {t: alt.t, kind: alt.kind} : null;
    s.t = t; s.s = held ? '' : d.s; s.f = d.f; s.held = held;
    if (had && !held && !t.trim() && !d.f.length) { spend(s.k, {scr: d.scr, pn: 0}, by, was.f, aside ? null : was.t.trim(), who.rev); s.k = ''; }
  }
  var lists = function(){ var u = ups(); return JSON.stringify(Object.keys(u).sort().map(function(k){ return [k, u[k].l]; })); }, knew = lists();
  if (d.up) {
    srv.news = (srv.news || 0) + 1;
    delete srv.up[d.dev]; d.over.forEach(function(k){ delete srv.up[k]; });
    if (d.up.length) srv.up[d.dev] = {kind: d.kind, at: clock, l: d.up};
  }
  if (!same || lists() !== knew) { s.k = s.k || key(); bump(); }
  return [200, Object.assign(held ? {held: 'secret', rev: s.rev, k: s.k} : {ok: true, rev: s.rev, k: s.k}, gone.length ? {gone: gone} : {})];
}
/* 관제소를 새로 — 판마다 빈 자리에서 */
function reset(){
  srv.st = {rev: clock, k: key(), t: '', s: '', f: [], alt: null, held: false, at: 0, kind: ''};
  srv.log = []; srv.went = []; srv.waits = []; srv.spent = []; srv.done = {}; srv.up = {}; timers = [];
}
function FD(){} FD.prototype.append = function(k, v){ this[k] = v; };
function screen(kind, o){
  o = o || {};
  var X = {posts: 0, gets: 0, on: true, store: Object.assign(o.store || {v: null}, {recs: (o.store || {}).recs || {}, wins: ((o.store || {}).wins || []).concat()}), pend: {}}, ls = {}, docs = {};
  function on(m){ return function(t, f){ (m[t] = m[t] || []).push(f); }; }
  X.store.wins.push(X);
  X.ta = {value: '', selectionStart: 0, selectionEnd: 0, addEventListener: on(ls), setSelectionRange: function(a, b){ this.selectionStart = a; this.selectionEnd = b; }};
  X.doc = {hidden: false, addEventListener: on(docs), activeElement: X.ta};
  X.win = {addEventListener: on(docs), localStorage: o.ls};
  X.slot = {innerHTML: '', addEventListener: function(t, f){ X.tap = function(k){ f({preventDefault: function(){}, target: {closest: function(){ return {getAttribute: function(){ return k; }}; }}}); }; }};
  X.f = []; X.s = '';
  X.files = []; X.blobs = {}; X.ups = 0; X.upMs = 100; X.seen = []; X.kept = []; X.once = null;
  /* 올리기 — `X.answer(이름)` 이 답을 정한다(없으면 받는다). 끊겨도 서버에는 닿는다 */
  X.upload = function(opt){
    var name = opt.body.f.name, id = 'd' + ('000000000000000' + (++srv.keys).toString(16)).slice(-16);
    X.ups++;
    return new Promise(function(res, rej){
      if (opt.signal) opt.signal.addEventListener('abort', function(){ X.cut = (X.cut || 0) + 1; rej(new Error('abort')); });
      setT(function(){
        if (!X.on) { rej(new Error('net')); return; }
        var a = X.answer && X.answer(name) || [200, {ok: true, f: {id: id, name: name, size: opt.body.f.size, img: false, type: ''}}];
        if (a[1].ok) srv.files[id] = name;
        res({status: a[0], redirected: false, text: function(){ return Promise.resolve(JSON.stringify(a[1])); }});
      }, X.upMs);
    });
  };
  X.fetch = function(url, opt){
    if (/\/file$/.test(url)) return X.upload(opt);
    if (opt.method) { X.posts++; X.last = opt; } else X.gets++;
    if (X.lose) return new Promise(function(){});              /* 서버에도 안 닿고 답도 없다 */
    return new Promise(function(res, rej){
      function reply(code, j){ setT(function(){ if (!X.on || X.mute) rej(new Error('net')); else res({status: code, redirected: false, text: function(){ return Promise.resolve(JSON.stringify(j)); }}); }, net / 2 + (opt.method ? X.slow || 0 : 0)); }
      if (opt.signal) opt.signal.addEventListener('abort', function(){ rej(new Error('abort')); });
      setT(function(){
        if (!X.on) { rej(new Error('net')); return; }
        if (opt.method) { var m = /&d=(.*)$/.exec(opt.body), a = write(JSON.parse(decodeURIComponent(m[1]))); reply(a[0], a[1]); return; }
        var r = /rev=(\d+)/.exec(url), rev = r ? +r[1] : -1, done = false;
        function end(){ if (!done) { done = true; if (srv.st.rev === rev) reply(304, {}); else reply(200, view()); } }
        if (!/wait=1/.test(url) || rev !== srv.st.rev || X.full) { end(); return; }
        srv.waits.push(end); setT(end, 20000);
      }, net / 2);
    });
  };
  X.win.AbortController = AbortController;
  new Function('window', 'document', 'fetch', 'setTimeout', 'clearTimeout', 'Date', 'FormData', SRC)(X.win, X.doc, X.fetch, setT, clearT, FakeDate, FD);
  P = X.win.WDDraft.pure;
  X.api = {url: '/issues/7/talk/draft', ta: X.ta, slot: X.slot, token: function(){ return 'tok'; }, gone: function(){ return false; }, waits: function(){ return false; },
    kind: function(){ return kind; }, now: function(){ return clock; }, join: function(a, b){ return a.trim() ? a + '\n\n' + b : b; },
    get: function(){ return {t: X.ta.value, s: X.ta.value || X.f.length ? X.s : '', f: X.f.slice()}; },
    set: function(d){ X.ta.value = d.t; X.f = d.f.slice(); X.s = d.s; }, 
    lost: function(l){
      var back = l.map(function(i){ return X.blobs[i]; }).filter(Boolean);
      X.f = X.f.filter(function(x){ return l.indexOf(String(x.id)) < 0; }); X.files = X.files.concat(back); X.box(); X.S.picked(); return back;
    },
    /* 파일 칸 — 창마다 제 것({f 안 올린 것, up 초안에 안 적힌 것})을 적고, 죽은 창의 것은 새로 연 창이 이어받는다(`draftFiles`·`filesBack`) */
    max: o.max === undefined ? 1000 : o.max, files: function(){ return X.files.slice(); },
    shed: function(l, n){ return X.api.lost(l.filter(function(i){ return X.blobs[i]; }).slice(0, n)); },
    landed: function(f, x){ X.files = X.files.filter(function(y){ return y !== f; }); X.f.push(x); X.blobs[x.id] = f; X.box(); X.S.picked(); X.api.save(); X.S.changed(); },
    safe: function(l){ X.kept = l; l.forEach(function(i){ X.safe[i] = 1; }); X.box(); }, theirs: function(l){ X.seen = l.map(function(x){ return x.kind + ' ' + x.why + ' ' + x.name; }); }, heirs: function(){ return o.heirs || []; }, win: function(){ return o.win || kind + X.store.wins.indexOf(X); },
    /* 저장소 — 열 때 한 번 읽고, 그 뒤로는 이 창이 적은 것과 다른 것만 보인다(`dmine`) */
    stored: function(first){ if (first) X.mine = X.store.v; return first || X.store.v !== X.mine ? X.raw() : null; }, save: function(){ X.put(); }};
  X.safe = {}; X.me = 'w' + (++srv.keys); X.store.boxes = X.store.boxes || {};
  X.box = function(){
    var up = X.f.filter(function(x){ return X.blobs[x.id] && !X.safe[x.id]; }).map(function(x){ return {id: x.id, f: X.blobs[x.id]}; });
    if (X.dead) return;
    if (X.files.length || up.length) X.store.boxes[X.me] = {f: X.files.slice(), up: up}; else delete X.store.boxes[X.me];
  };
  X.boxes = function(){
    X.store.wins.forEach(function(Y){
      var v = Y.dead && X.store.boxes[Y.me];
      if (!v) return;
      delete X.store.boxes[Y.me];
      v.up.forEach(function(x){
        var on = X.f.some(function(y){ return y.id === x.id; });
        if (!on && X.S.has(x.id)) return;
        if (!on) X.f.push({id: x.id, name: x.f.name, size: x.f.size, img: false, type: ''});
        X.blobs[x.id] = x.f; if (X.S.has(x.id)) X.safe[x.id] = 1;
      });
      X.files = v.f.filter(function(f){ return !X.f.some(function(x){ return x.name === f.name; }); }).concat(X.files);
    });
    X.box(); X.S.picked();
  };
  X.raw = function(){ return X.store.v && JSON.parse(X.store.v); };
  X.put = function(){
    var t = X.ta.value, same = X.once && X.once.t === t, p = same ? X.once.p : undefined;
    X.store.v = X.mine = t || X.f.length || !X.S.clean() ? JSON.stringify(Object.assign({t: t, s: X.s, f: X.f, at: clock, p: p, w: same ? X.once.f : undefined, n: same ? X.once.files : undefined}, X.S.mark())) : null;
  };
  /* 되살리기 — 저장소의 글과 답을 못 받은 말풍선의 기록들(`sentRecs`). 관제소에 그 글이 갔는지 묻고(`onceAsk`) 나서 맞춘다 */
  var d0 = X.raw(), recs = Object.keys(X.store.recs).map(function(k){ return X.store.recs[k]; }).sort(function(a, b){ return a.at - b.at; }), parts = d0 && d0.t ? [d0.t] : [], asks = [];
  if (d0) { X.s = d0.s || ''; X.f = d0.f || []; if (d0.p) { X.once = {t: d0.t, p: d0.p, f: d0.w || d0.f, files: d0.n}; asks.push(X.once); } }
  recs.forEach(function(c){
    if (!asks.some(function(a){ if (a.p.dn === c.p.dn) a.rec = c.rec; return a.p.dn === c.p.dn; })) asks.push(c);
    if (c.t && !parts.some(function(t){ return t.indexOf(c.t) >= 0; })) parts.splice(parts.length - (d0 && d0.t ? 1 : 0), 0, c.t);
  });
  if (o.late) X.once = null; else if (recs.length === 1 && !(d0 && d0.t)) X.once = asks[0];
  X.api.since = recs.length ? recs[recs.length - 1].at : 0;
  function whole(){ var t = parts.join('\n'); return o.late ? t ? t + '\n\n' + o.late : o.late : t; }      /* `late` 는 실리는 동안 친 글이다(이슈 #20851) */
  X.ta.value = whole(); X.api.late = !!o.late;
  X.api.held = [].concat.apply([], recs.map(function(c){ return P.ids(c.f); }));
  X.S = X.win.WDDraft.bind({}, X.api);
  if (o.late) X.S.changed();      /* 제품도 되살리자마자 적는다 — 안 그러면 곧바로 닫을 때 잃는다 */
  X.ask = function(c){
    var a = asked(Object.assign({text: c.t, fids: P.ids(c.f || [])}, c.p)), went = a.went, no = a.no, own = X.once === c, at = parts.indexOf(c.t);
    if (!went) X.S.changed();
    if (!went && no && X.tore) X.tore(c.f || []);
    /* 지운 기록의 임자가 살아 있으면 `storage` 사건을 듣고 다시 적는다(`recHold`) */
    X.store.wins.forEach(function(Y){ if (Y !== X && !Y.dead && Y.pend[c.rec]) setT(function(){ if (!Y.dead && Y.pend[c.rec]) X.store.recs[c.rec] = Y.pend[c.rec]; }, 1); });
    delete X.store.recs[c.rec];
    if (!went) return;
    if (own) X.once = null;
    if ((at >= 0 || !c.t) && X.ta.value === whole()) { if (at >= 0) parts.splice(at, 1); X.ta.value = whole(); X.f = X.f.filter(function(x){ return P.ids(c.f).indexOf(String(x.id)) < 0; }); }
    X.S.changed();
  };
  X.fire = function(t, e){ (ls[t] || []).concat(docs[t] || []).forEach(function(f){ f(e || {}); }); };
  X.set = function(t){ X.ta.value = t; X.ta.selectionStart = X.ta.selectionEnd = t.length; if (!t) X.once = null; X.S.changed(); };
  X.type = async function(t, ms){ for (var i = 0; i < t.length; i++) { X.set(X.ta.value + t[i]); await run(ms || 60); } };
  X.pick = function(name, size){ var f = {name: name, size: size || 10}; X.files.push(f); X.box(); X.S.picked(); return f; };
  X.names = function(){ return X.f.map(function(x){ return x.name; }).concat(X.files.map(function(f){ return '+' + f.name; })); };
  X.hide = function(v){ X.doc.hidden = v; X.fire('visibilitychange'); };
  /* 창을 닫는다 — 저장소는 남고 이 창은 더 아무것도 안 한다 */
  X.close = function(){ X.hide(true); X.dead = true; X.on = false; };
  function press(){ var t = X.ta.value, r = X.S.press(X.once && !(X.once.files || []).length && X.once.t === t && !X.files.length && P.ids(X.f).join() === P.ids(X.once.f).join() ? X.once.p : undefined); r.text = t; r.f = X.f; r.files = X.files; return r; }
  function cut(r){ X.ta.value = ''; X.f = []; X.files = []; X.s = ''; X.box(); X.S.cut(r); X.S.picked(); X.once = null; X.S.changed(); }
  function hand(r){ return deliver(Object.assign({text: r.text, fids: P.ids(r.f), imgs: r.files.map(function(f){ return f.name; })}, r.fields)); }
  function landed(r, a){
    delete X.store.recs[r.rec]; delete X.pend[r.rec];
    if (a[0] === 200 || a[1].same) { X.S.done(r, 'sent'); return; }
    if (a[1].spent && X.gave) X.gave(r.text, r.f.concat(r.files));
    X.f = r.f.concat(X.f.filter(function(x){ return !r.f.some(function(y){ return y.id === x.id; }); })); X.files = r.files.concat(X.files); X.box(); X.S.picked(); X.set(X.ta.value ? r.text + '\n' + X.ta.value : r.text); X.S.done(r, a[1].spent ? 'new' : 'back');
  }
  /* 말풍선만 떠나고 답은 안 기다린다. 보낸 글은 답을 받을 때까지 제 기록으로 저장소에 남는다(`dsentKeep`). `lag` 뒤에 닿고(`lag` 가 없으면 못 간 채 남는다)
     답까지 20ms. `X.back(표)` 는 못 간 것을 다시 보낸다 */
  X.mail = function(lag){
    var r = press(); r.rec = 'r' + (++srv.keys); X.pend[r.rec] = X.store.recs[r.rec] = {t: r.text, f: r.f, p: r.fields, at: clock, rec: r.rec, files: r.files};
    cut(r);
    if (lag) setT(function(){ X.back(r); }, lag);
    return r;
  };
  X.back = function(r){ var a = hand(r); setT(function(){ if (!X.dead) landed(r, a); }, 20); };
  /* 글이 글 칸에 남은 채 나가는 보내기(끝난 뒤로, 예약) — `lag` 뒤에 닿는다. 됐거나 이미 나간 글이면 글 칸을 비운다(`sentClear`·`unsent`) */
  X.stay = async function(lag){
    var r = press(), a;
    await run(lag); a = hand(r);
    if (a[0] === 200 || a[1].same) { X.f = []; X.files = []; X.S.done(r, 'sent'); X.set(''); } else X.S.done(r, a[1].spent ? 'new' : 'back');
    return a;
  };
  /* 말풍선 보내기 → 답. `lag` 뒤에 서버에 닿는다 */
  X.send = async function(lag){
    var r = press(); cut(r);
    await run(lag || 20);
    if (X.on === false) return [0, {}, r];
    var a = hand(r); await run(20);
    landed(r, a);
    return [a[0], a[1], r];
  };
  recs.forEach(function(c){ X.f = X.f.concat((c.f || []).filter(function(x){ return !X.f.some(function(y){ return y.id === x.id; }); })); });
  X.boxes();
  if (asks.length) setT(function(){ if (!X.dead) { asks.forEach(X.ask); X.S.start(); } }, net); else
  X.S.start();
  return X;
}
"""


def _world(body):
    src = ("var SRC = " + json.dumps(ui.DRAFTSYNC_JS) + ";\n" + _WORLD
           + "(async function(){ var o = {};\n" + body + "\nconsole.log(JSON.stringify(o)); })().catch(function(e){ console.error(e); process.exit(1); });")
    return _node(src)


TWO = "var A = screen('phone'), B = screen('desk'); await run(100);\n"


def test_typed_text_reaches_the_other_screen_both_ways():
    o = _world(TWO + """
      await A.type('폰에서 친 글'); var t0 = clock; while (B.ta.value !== '폰에서 친 글' && clock - t0 < 5000) await run(50);
      o.ms = clock - t0; await B.type(' 이어 씀'); await run(3000); o.a = A.ta.value; o.b = B.ta.value; o.alt = srv.st.alt; o.line = A.slot.innerHTML + B.slot.innerHTML;
      A.posts = B.posts = A.gets = B.gets = 0; await run(60000); o.posts = A.posts + B.posts; o.gets = A.gets + B.gets;""")
    assert o["ms"] <= 1000 and o["a"] == o["b"] == "폰에서 친 글 이어 씀" and o["alt"] is None and o["line"] == ""
    assert o["posts"] == 0 and o["gets"] <= 8                       # 쉬는 동안은 20초에 하나씩뿐이다 — 되울림이 없다


def test_long_typing_is_pushed_every_two_seconds():
    o = _world(TWO + "await A.type('가'.repeat(100), 100); o.posts = A.posts; await run(3000); o.b = B.ta.value.length;")
    assert 4 <= o["posts"] <= 6 and o["b"] == 100


@pytest.mark.parametrize("then", ["join", "send"])
def test_screen_being_typed_in_is_not_touched(then):
    """둘이 함께 친다 — 치는 동안 제 글자는 그대로고, 멎으면 나중에 친 쪽이 남고 진 글은 한 줄에 선다. 관제소에는 이긴 글의 앞 토막도 남아 있지만 보이지 않고,
    그 글을 보내면 관제소가 던다."""
    o = _world(TWO + """
      A.set('함께 쓰던 '); await run(3000);
      var a = A.ta.value, b = B.ta.value; o.kept = true;
      for (var i = 0; i < 30; i++) { a += 'a'; A.set(A.ta.value + 'a'); await run(90); if (A.ta.value !== a) o.kept = false; b += 'b'; B.set(B.ta.value + 'b'); await run(90); if (B.ta.value !== b) o.kept = false; }
      await run(5000); o.a = A.ta.value; o.b = B.ta.value; o.kind = srv.st.alt.kind; o.la = A.slot.innerHTML; o.lb = B.slot.innerHTML; o.posts = A.posts + B.posts;
      if ('%s' === 'send') { await B.send(); await run(3000); o.v = [A.ta.value, B.ta.value, srv.st.alt]; o.after = [A.slot.innerHTML, B.slot.innerHTML]; }
      A.tap('join'); await run(3000); o.joined = [A.ta.value, B.ta.value, srv.st.alt, A.slot.innerHTML, B.slot.innerHTML];""" % then)
    assert o["kept"] and o["a"] == o["b"] == "함께 쓰던 " + "b" * 30
    lost = "함께 쓰던 " + "a" * 30
    assert o["kind"] == "phone" and "폰에서 쓰던 글이 따로 있다" in o["la"] and f"<q>{lost}</q>" in o["la"] and o["la"] == o["lb"]
    assert o["posts"] < 40
    if then == "send":
        assert o["v"] == ["", "", {"t": lost, "kind": "phone"}] and o["after"] == [o["la"]] * 2
    both = lost if then == "send" else "함께 쓰던 " + "b" * 30 + "\n\n" + lost
    assert o["joined"] == [both, both, None, "", ""]


def test_composing_field_waits_but_a_stale_composition_does_not():
    o = _world(TWO + """
      B.set('가'); await run(3000); A.fire('compositionstart'); A.set('가'); await run(2500);
      B.set('가나'); await run(4000); o.during = A.ta.value; A.fire('compositionend'); await run(1000); o.after = A.ta.value;
      A.fire('compositionstart'); A.set('가나다'); await run(3000); B.set('가나다라'); await run(12000); o.stale = A.ta.value;""")
    assert o == {"during": "가", "after": "가나", "stale": "가나다라"}


def test_caret_stays_with_its_letters():
    o = _world(TWO + """
      A.set('앞 뒤'); await run(3000); B.ta.selectionStart = B.ta.selectionEnd = 3; A.set('앞 가운데 뒤'); await run(3000); o.at = [B.ta.value, B.ta.selectionStart];
      B.ta.selectionStart = B.ta.selectionEnd = 1; A.set('앞 가운데 뒤 끝'); await run(3000); o.at2 = B.ta.selectionStart;""")
    assert o == {"at": ["앞 가운데 뒤", 7], "at2": 1}


def test_send_clears_both_and_never_comes_back():
    o = _world(TWO + """
      await A.type('보낼 글'); await A.send(2000); o.mid = A.ta.value; await run(3000);
      o.a = [A.ta.value, B.ta.value, srv.log.slice(), srv.st.alt];
      await A.type('둘째'); await A.send(5); await A.type('셋째'); await run(3000); o.b = [A.ta.value, B.ta.value, srv.log.length, srv.st.alt];""")
    assert o == {"mid": "", "a": ["", "", ["보낼 글"], None], "b": ["셋째", "셋째", 2, None]}


@pytest.mark.parametrize("lag", [5, 500])
def test_send_before_the_first_upload_answered_leaves_no_ghost(lag):
    """처음 올리기의 답(열쇠)이 오기 전에 눌렀다 — 서버가 못 비운 글을 이 화면이 비운다."""
    o = _world(TWO + "A.set('빠른 글'); await run(710); await A.send(%d); await run(4000); o.v = [A.ta.value, B.ta.value, srv.st.t, srv.log, srv.st.alt];" % lag)
    assert o["v"] == ["", "", "", ["빠른 글"], None]


def test_typing_while_the_message_is_still_going_up():
    o = _world(TWO + """
      A.set('첫 글'); await run(3000); var go = A.send(6000); await run(100); A.set('다음'); await run(3000); o.during = A.ta.value; await go; await run(3000);
      o.v = [A.ta.value, B.ta.value, srv.log, srv.st.alt];""")
    assert o == {"during": "다음", "v": ["다음", "다음", ["첫 글"], None]}


def test_other_screen_keeps_the_text_until_the_message_lands():
    """올리던 중에 눌렀다 — 그 답이 늦게 와도 보내기가 닿기 전에 서버의 글을 비우지 않는다(보내기가 실패하면 그 글이 남는다)."""
    o = _world(TWO + """
      A.set('가'); await run(3000); A.set('가나'); await run(710); var go = A.send(4000); await run(3000); o.during = [A.ta.value, B.ta.value, A.posts]; await go; await run(3000);
      o.v = [A.ta.value, B.ta.value, srv.log, srv.st.alt];""")
    assert o == {"during": ["", "가나", 2], "v": ["", "", ["가나"], None]}


def test_own_upload_seen_before_its_answer_does_not_undo_a_deletion():
    o = _world(TWO + """
      A.set('가'); await run(3000); A.slow = 3000; A.set('가나'); await run(710); A.set('가'); await run(2500); o.held = A.ta.value; await run(6000);
      o.v = [A.ta.value, B.ta.value, srv.st.alt];""")
    assert o == {"held": "가", "v": ["가", "가", None]}


def test_both_press_send_and_only_one_goes():
    o = _world(TWO + """
      A.set('한 번만'); await run(3000); var x = A.send(100), y = B.send(150); o.codes = [(await x)[0], (await y)[0]]; await run(3000);
      o.v = [A.ta.value, B.ta.value, srv.log, srv.st.alt];""")
    assert o == {"codes": [200, 409], "v": ["", "", ["한 번만"], None]}


def test_edited_text_stays_when_the_other_screen_sent_first():
    o = _world(TWO + """
      A.set('같은 글'); await run(3000); var x = A.send(5); B.set('같은 글 고침'); var y = B.send(100); await x; o.code = (await y)[0]; await run(4000);
      o.v = [A.ta.value, B.ta.value, srv.log, srv.st.alt];""")
    assert o == {"code": 409, "v": ["같은 글 고침", "같은 글 고침", ["같은 글"], None]}


def test_failed_send_keeps_the_draft_for_the_other_screen():
    o = _world(TWO + """
      A.set('못 간 글'); await run(3000); var r = A.S.press(); A.S.cut(r); A.ta.value = ''; A.api.save(); A.S.changed(); await run(4000);
      o.v = [A.ta.value, B.ta.value]; A.set('못 간 글'); A.S.done(r, 'back'); var n = A.posts; await run(4000); o.w = [A.ta.value, B.ta.value, A.posts - n];""")
    assert o == {"v": ["", "못 간 글"], "w": ["못 간 글", "못 간 글", 0]}


def test_offline_screen_does_not_bring_sent_text_back():
    o = _world(TWO + """
      A.set('쓰던 글'); await run(3000); A.on = false; await B.send(5); await run(5000); A.on = true; await run(40000); o.clean = [A.ta.value, B.ta.value];
      A.set('둘째 글'); await run(3000); A.on = false; A.set('둘째 글 고침'); await run(5000); await B.send(5); await run(5000); A.on = true; await run(60000);
      o.v = [A.ta.value, B.ta.value, srv.st.alt && srv.st.alt.t]; A.tap('drop'); await run(3000); o.gone = [srv.st.alt, B.slot.innerHTML];""")
    assert o == {"clean": ["", ""], "v": ["", "", "둘째 글 고침"], "gone": [None, ""]}


def test_lost_answer_of_an_upload_does_not_undo_a_deletion():
    o = _world(TWO + """
      A.set('가'); await run(3000); A.set('가나'); A.mute = true; await run(760); A.set('가'); await run(500); A.mute = false; await run(30000);
      o.v = [A.ta.value, B.ta.value, srv.st.alt];""")
    assert o["v"] == ["가", "가", None]


@pytest.mark.parametrize("left", ["", "쓰던"])
def test_deletion_right_after_a_reload_is_not_undone_by_ones_own_last_upload(left):
    """치자마자 떠난 창의 마지막 올리기는 답 없이 닿는다. 다시 연 창이 첫 상태를 받기 전에 지운 글자는 되살아나지도, 진 글로 남지도 않는다(이슈 #20860)."""
    o = _world(TWO + """
      A.set('쓰던 글'); await run(100); var st = A.store; A.mute = true; A.hide(true); await run(1000); A.close(); o.up = [srv.st.t, JSON.parse(st.v).g];
      A = screen('phone', {store: st}); A.set(LEFT); await run(8000); o.v = [A.ta.value, B.ta.value, srv.st.t, srv.st.alt];""".replace("LEFT", json.dumps(left)))
    assert o == {"up": ["쓰던 글", '["","",[]]'], "v": [left, left, left, None]}


def test_reload_still_follows_another_screens_later_text():
    """떠난 뒤 다른 기기가 이어 쓴 글은 제 마지막 올리기가 아니다 — 안 고친 채 다시 연 창은 그 글을 따른다."""
    o = _world(TWO + """
      A.set('쓰던 글'); await run(100); var st = A.store; A.mute = true; A.hide(true); await run(3000); A.close(); B.set('쓰던 글 이어'); await run(3000);
      A = screen('phone', {store: st}); await run(8000); o.v = [A.ta.value, B.ta.value, srv.st.t];""")
    assert o == {"v": ["쓰던 글 이어"] * 3}


@pytest.mark.parametrize("before, kept, other, want, alt", [
    ("남긴 글", "남긴 글", None, "남긴 글\n\n친 글", None),                        # 이 기기에 남긴 글
    ("남긴 글", None, None, "남긴 글\n\n친 글", None),                              # 관제소에만 있다
    ("남긴 글", "남긴 글", "남긴 글 이어", "남긴 글 이어\n\n친 글", None),           # 닫힌 동안 다른 기기가 이어 썼다
    ("남긴 글", "남긴 글", "", "친 글", None),                                        # 닫힌 동안 다른 기기가 보냈거나 지웠다
    ("남긴 글", "남긴 글 더", "남긴 글 이어", "남긴 글 더\n\n친 글", "남긴 글 이어"),     # 남긴 글이 아직 안 올라갔다 — 어디까지가 저쪽 글인지 모르니 따로 둔다
    ("", None, None, "친 글", None),
])
def test_text_typed_while_loading_goes_after_the_kept_one(before, kept, other, want, alt):
    """스크립트가 오기 전에 친 글은 저쪽 글을 못 보고 친 것이다 — 갈린 글로 치지 않고 남긴 글 뒤에 잇는다(이슈 #20851)."""
    o = _world(TWO + f"var before = {json.dumps(before)}, kept = {json.dumps(kept)}, other = {json.dumps(other)};" + """
      A.set(before); await run(3000); var st = A.store; A.close(); st.v = kept === null ? null : JSON.stringify(Object.assign(JSON.parse(st.v), {t: kept}));
      if (other !== null) { B.set(other); await run(3000); }
      A = screen('phone', {store: st, late: '친 글'}); o.here = A.ta.value; await run(8000); o.v = [A.ta.value, B.ta.value, srv.st.t, srv.st.alt && srv.st.alt.t];""")
    assert o == {"here": f"{kept}\n\n친 글" if kept else "친 글", "v": [want, want, want, alt]}


def test_sending_the_text_typed_while_loading_leaves_the_kept_one_alone():
    """첫 상태를 받기 전에 보냈다 — 그 글만 나가고, 뒤에 새로 친 글을 저쪽 글 뒤에 잇지 않는다."""
    o = _world(TWO + """
      B.set('저쪽 글'); await run(3000); A.close(); A = screen('phone', {late: '친 글'}); await A.send(20); await run(4000); o.v = [A.ta.value, srv.went.length];""")
    assert o["v"][1] == 1 and "친 글" not in o["v"][0]


def test_reload_restart_and_foreign_draft():
    o = _world(TWO + """
      A.set('쓰던 글'); await run(3000); var st = A.store; A.hide(true); B.set('쓰던 글 더'); await run(3000); A = screen('phone', {store: st}); await run(500); o.reload = A.ta.value;
      srv.st = {rev: 0, k: '', t: '', s: '', f: [], alt: null, held: false, at: 0, kind: ''}; srv.waits.splice(0).forEach(function(w){ w(); }); await run(8000);
      o.forgot = [A.ta.value, B.ta.value, srv.st.t]; A.hide(true);
      A = screen('phone', {store: {v: JSON.stringify({t: '쓰던 글 더\\n공유한 글', at: clock, f: []})}}); await run(4000); o.shared = [A.ta.value, B.ta.value, srv.st.alt];
      A.hide(true); await run(100); A = screen('phone'); await run(500); o.fresh = A.ta.value;""")
    shared = "쓰던 글 더\n공유한 글"
    assert o == {"reload": "쓰던 글 더", "forgot": ["쓰던 글 더"] * 3, "shared": [shared, shared, None], "fresh": shared}


def test_deleting_offline_survives_a_reload():
    o = _world(TWO + """
      A.set('지울 글'); await run(3000); A.on = false; A.set(''); await run(1000); var st = A.store; o.mark = !!st.v; A.hide(true);
      A = screen('phone', {store: st}); await run(4000); o.v = [A.ta.value, B.ta.value, st.v];""")
    assert o == {"mark": True, "v": ["", "", None]}


def test_secret_stays_here_and_leaves_the_other_text_alone():
    o = _world(TWO + """
      A.set('접속 '); await run(3000); A.set('접속 SECRET'); await run(3000); o.v = [A.ta.value, B.ta.value, srv.st.t, B.slot.innerHTML]; o.line = A.slot.innerHTML;
      var n = A.posts; await run(20000); o.again = A.posts - n; A.set('접속 완료'); await run(3000); o.w = [B.ta.value, A.slot.innerHTML];
      A.set('SECRET'); await run(3000); A.set(''); await run(3000); o.x = [A.ta.value, B.ta.value, A.slot.innerHTML];""")
    assert o["v"] == ["접속 SECRET", "접속 ", "", ""] and "비밀값으로 보여 이 기기에만 둔다" in o["line"] and o["again"] == 0
    assert o["w"] == ["접속 완료", ""] and o["x"] == ["", "", ""]


def test_files_and_text_changed_on_different_screens_do_not_collide():
    o = _world(TWO + """
      srv.files.d0123456789abcdef = 1; A.f = [{id: 'd0123456789abcdef', name: 'a.png', img: true}]; A.S.changed(); await run(500); o.at = P.ids(B.f); 
      var go = B.type('치는 중'.repeat(6), 100); A.f = A.f.concat([{id: 5, name: 'b'}]); A.S.changed(); await run(600); o.mid = P.ids(B.f); await go; await run(3000);
      o.v = [A.ta.value === B.ta.value, P.ids(A.f), srv.st.alt];""")
    d = "d0123456789abcdef"
    assert o == {"at": [d], "mid": [d, "5"], "v": [True, [d, "5"], None]}


PAIR = "var st = {v: null}, pst = {v: null}, P0 = screen('phone', {store: pst}), D1 = screen('desk', {store: st}), D2 = screen('desk', {store: st}); await run(100);\n"
END = "o.v = [P0.ta.value, D1.ta.value, D2.ta.value, srv.st.t]; o.alt = srv.st.alt && srv.st.alt.t; o.log = srv.log;"


def test_second_window_of_the_same_device_is_just_another_screen():
    """같은 기기의 창 둘도 관제소를 거쳐 맞는다 — 받은 글을 되올리지 않고, 막 지운 글자를 되살리지 않는다."""
    o = _world(PAIR + """
      D1.set('가나'); await run(1500); o.t = D2.ta.value; D1.set('가'); await run(3000); o.n = D2.posts; D2.set('가다'); await run(1500);""" + END)
    assert o["t"] == "가나" and o["n"] == 0 and o["v"] == ["가다"] * 4 and o["alt"] is None


def test_device_store_keeps_what_another_window_has_not_uploaded():
    """저장소 칸 하나를 창 둘이 쓴다 — 안 고친 창은 저쪽의 안 올린 글을 안 덮고, 고친 창은 진 글로 챙긴 뒤 덮는다. 저쪽 창이 닫혀도 글이 남는다."""
    o = _world(PAIR + """
      D1.set('공통'); await run(3000); D1.on = false; D1.set('공통 못 올린 것'); await run(3000); P0.set('공통 폰'); await run(3000);
      o.kept = [D1.raw().t, D2.ta.value]; D1.close(); D2.set('공통 폰 둘째 창'); await run(4000);""" + END)
    assert o["kept"] == ["공통 못 올린 것", "공통 폰"] and o["v"][::2] == ["공통 폰 둘째 창"] * 2 and o["alt"] == "공통 못 올린 것"


def test_text_pressed_with_an_old_key_comes_back_when_another_text_went_with_it():
    """데스크톱이 앞 글을 누르고 다음 글을 쳤고, 폰이 그 다음 글을 앞 열쇠로 눌렀다 — 그 열쇠로 나간 것은 앞 글이다. 폰은 제 글을 돌려받는다."""
    o = _world(PAIR + """
      D1.set('앞 글'); await run(3000); D1.mail(4000); D1.set('다음 글'); await run(2000); o.seen = P0.ta.value; P0.mail(3000); await run(3010); P0.set(P0.ta.value + '그 다음'); await run(5000);""" + END)
    assert o["seen"] == "다음 글" and o["v"] == ["다음 글\n그 다음"] * 4 and o["log"] == ["앞 글"]


def test_window_does_not_erase_a_draft_its_sibling_is_sending():
    """둘째 창이 누르고 이어 친 글까지 보냈다 — 첫째 창은 제가 지운 것이 아니니, 가려질 때 빈 글을 올리지 않는다."""
    o = _world(PAIR + """
      D2.set('가'); await run(3000); D2.mail(3000); await run(300); D2.set('나'); await run(100); D2.mail(5); await run(200); D1.hide(true); o.n = D1.posts; await run(8000); D1.hide(false); await run(3000);""" + END)
    assert o["n"] == 0 and o["v"] == [""] * 4 and sorted(o["log"]) == ["가", "나"]


@pytest.mark.parametrize("who", ["D1", "P0"])
def test_stuck_message_comes_back_when_its_draft_became_another_text(who):
    """못 간 말풍선의 초안을 다른 창이나 폰이 다른 글로 갈아 보냈다 — 끊긴 창은 그것을 모른다. 나간 것은 그 글이니 말풍선의 글은 돌아온다."""
    o = _world(PAIR + """
      D2.set('가'); await run(3000); D2.on = false; var r = D2.mail(); await run(500); %s.set('나다'); await run(3000); %s.mail(5); await run(3000);
      D2.on = true; await run(40000); o.text = r.text; D2.back(r); await run(4000);""" % (who, who) + END)
    assert o["log"] == ["나다"] and o["v"] == ["가"] * 4


def test_stuck_message_is_dropped_when_the_same_text_went_or_was_erased():
    o = _world(PAIR + """
      D2.set('가'); await run(3000); var r = D2.mail(); await run(500); P0.mail(5); await run(2000); D2.back(r); await run(3000);""" + END + """
      D2.set('나'); await run(3000); r = D2.mail(); await run(500); P0.set(''); await run(2000); D2.back(r); await run(3000); o.w = [P0.ta.value, D2.ta.value, srv.st.t, srv.log];""")
    assert o["v"] == [""] * 4 and o["log"] == ["가"] and o["w"] == ["", "", "", ["가"]]


def test_loser_is_added_to_what_the_console_holds_now():
    """끊겼던 창이 진 글을 올린다 — 그 사이 관제소에 붙은 진 글을 읽은 뒤에 더해야 옛것으로 안 덮는다."""
    o = _world(PAIR + """
      D1.set('공통'); await run(3000); D1.on = P0.on = false; D1.set('공통 하나'); P0.set('공통 둘'); await run(200); D2.set('공통 셋'); await run(3000);
      P0.on = true; await run(40000); o.one = srv.st.alt.t; D1.on = true; await run(40000);""" + END)
    assert "공통 둘" in o["one"] and o["v"] == ["공통 셋"] * 4 and all(x in o["alt"] for x in ("공통 하나", "공통 둘"))


@pytest.mark.parametrize("leave", [False, True])
def test_dropping_the_loser_spares_one_added_unseen(leave):
    """올린 글이 관제소의 것과 이미 같으면 판을 안 견주고 받는다 — 그 답의 판에 붙어 있는 진 글을 이 창은 모른다. [버리기]는 본 것만 버리고, 곧바로 떠나도 그렇다."""
    o = _world(TWO + """
      A.set('글'); srv.st.alt = {t: '본 것', kind: 'desk'}; bump(); await run(3000);
      A.mute = true; srv.st.t = '글 더'; srv.st.alt = {t: '본 것\\n\\n못 본 것', kind: 'desk'}; bump(); await run(50); A.mute = false; A.set('글 더'); await run(760); o.line = A.slot.innerHTML; o.posts = A.posts;
      A.tap('drop'); if (%s) { A.hide(true); await run(3000); A.hide(false); } await run(9000); o.alt = srv.st.alt.t; o.after = A.slot.innerHTML; o.posts = A.posts - o.posts;""" % json.dumps(leave))
    assert "<q>본 것</q>" in o["line"] and "못 본 것" in o["alt"] and "못 본 것" in o["after"] and o["posts"] <= 2


def test_loser_inside_the_field_is_kept_until_the_field_is_uploaded():
    """진 글을 이 창의 글 칸이 품고 있다 — 올리기 전에 다른 글이 그 칸을 갈면, 품었다고 덜어 낸 토막이 사라진다."""
    o = _world(PAIR + """
      D1.set('가'); await run(3000); D1.on = false; D1.set('가 끊긴 글'); await run(100); D2.set('가 저쪽'); await run(3000); D1.on = true; while (D1.ta.value !== '가 저쪽') await run(10); D1.on = false;
      D1.set('가 끊긴 글을 다시'); await run(100); D1.set('딴 글'); await run(3000); D1.on = true; await run(40000);""" + END)
    assert o["v"] == ["딴 글"] * 4 and "끊긴 글" in o["alt"]


def test_loser_survives_a_reload_beside_a_stuck_message():
    o = _world(PAIR + """
      D1.set('공통'); await run(3000); D1.on = false; D1.set('공통 끊긴 글'); await run(100); D2.set('공통 저쪽'); await run(3000); D1.on = true; while (D1.ta.value !== '공통 저쪽') await run(10); D1.on = false;
      D1.mail(); await run(1000); D1.close(); D1 = screen('desk', {store: st}); await run(5000);""" + END)
    assert o["v"] == ["공통 저쪽"] * 4 and o["alt"] == "공통 끊긴 글"


def test_message_record_belongs_to_its_window():
    """둘째 창의 못 간 말풍선을 새로 연 첫째 창이 글 칸에 되살렸고, 그 초안이 다른 글로 갈렸다 — 둘째 창을 새로 읽어도 그 글이 있다. 두 창의 기록은 서로 안 덮는다."""
    o = _world(PAIR + """
      D1.on = false; D1.set('하나'); D1.mail(); D2.set('둘'); await run(1000); D2.mail(); o.recs = Object.keys(st.recs).length; await run(1000);
      D1.close(); D1 = screen('desk', {store: st}); await run(3000); o.back = [D1.ta.value, Object.keys(st.recs).length]; P0.set('폰이 간 글'); await run(3000); D2.close(); D2 = screen('desk', {store: st}); await run(4000);""" + END)
    assert o["recs"] == 2 and o["back"] == ["하나\n둘", 1] and all("둘" in x for x in o["v"])


def test_reloaded_message_that_another_device_sent_does_not_stand_again():
    """못 간 말풍선째 새로 읽었다 — 그 글을 폰이 이미 보냈으면 관제소의 물음이 그렇다고 답한다. 초안으로 다시 올리지 않는다."""
    o = _world(PAIR + """
      D1.set('한 번'); await run(3000); D1.on = false; D1.mail(); await run(500); P0.mail(5); await run(2000); D1.close(); D1 = screen('desk', {store: st}); await run(5000);""" + END)
    assert o["v"] == [""] * 4 and o["log"] == ["한 번"]


def test_text_uploaded_by_a_reloaded_window_is_cleared_when_the_message_lands():
    """말풍선이 아직 가는 중인데 새로 연 창이 그 글을 제 글로 올렸다 — 관제소는 다른 화면의 새 글로 알고 남긴다. 보낸 창이 비운다."""
    o = _world(PAIR + """
      D1.set('가'); D1.S.stop; D1.mail(3000); await run(300); D2.close(); D2 = screen('desk', {store: st}); await run(1500); o.up = srv.st.t; await run(4000);""" + END)
    assert o["up"] == "가" and o["v"] == [""] * 4 and o["log"] == ["가"]


def test_news_of_files_does_not_erase_what_a_message_still_carries():
    """말풍선의 첨부 하나를 다른 화면이 뺐다. 이 화면이 못 올린 파일의 소식을 고치며 남은 첨부까지 관제소에서 지우면, 그 말풍선은 「지운 글」이 된다."""
    o = _world(TWO + """
      A.pick('x'); A.pick('y'); await run(3000); A.pick('z', 9999); await run(3000); var r = A.mail();
      B.f.splice(0, 1); B.S.picked(); B.S.changed(); await run(3000); o.st = srv.st.f.map(function(x){ return x.name; }); o.up = Object.keys(ups()).length;
      A.back(r); await run(3000); o.went = srv.went; o.v = [A.names(), B.names(), srv.st.f];""")
    assert o["st"] == ["y"] and o["up"] == 0
    assert o["went"] == [["x", "y", "z"]] and o["v"] == [[], [], []]


def test_window_does_not_take_back_from_the_store_what_its_message_carries():
    """돌려받은 첨부를 든 다른 창이 저장소에 적었다. 그 첨부를 싣고 가는 창이 번호째 이어받으면, 뺀 화면과 넣는 화면이 번갈아 올리기를 안 멈춘다."""
    o = _world("""
      var st = {v: null}, D = screen('desk', {store: st}); await run(200); D.pick('x'); await run(3000); var x = D.f[0]; D.mail();
      st.v = JSON.stringify({t: '딴 창의 글', s: '', f: [x], at: clock, r: 0, g: JSON.stringify(['', '', []]), k: '', e: clock}); D.set('다음 글'); await run(3000);
      o.v = [D.names(), D.ta.value, srv.st.alt.t];""")
    assert o["v"] == [[], "다음 글", "딴 창의 글"]


def test_returned_message_takes_back_only_its_own_files():
    """돌려받은 글을 새로 친 것으로 치되, 그 사이 받아 둔 남의 첨부까지 쥐면 그 화면이 보낸 뒤에도 남아 또 나간다."""
    o = _world(TWO + """
      A.pick('x'); A.set('글'); await run(3000); var r = A.mail(3000); await run(100); B.f = []; B.S.picked(); B.set('글 더'); await B.send(); B.pick('y'); await run(1500); o.mid = A.names();
      await run(1365); B.mail(5); await run(60); o.now = [A.names(), A.ta.value]; await run(9000); o.v = [A.names(), B.names(), A.ta.value]; o.went = srv.went; o.log = srv.log;""")
    assert o["mid"] == ["y"] and o["went"] == [[], ["y"]] and o["log"] == ["글 더", ""]
    assert o["v"] == [["x"], ["x"], "글"]


@pytest.mark.parametrize("lag,left", [(1, ["y"]), (300, [])])
def test_file_removed_right_before_the_press_stays_removed(lag, left):
    """빼자마자 누르면 뺀 것을 아직 못 알렸다 — 관제소는 이 누름이 안 실은 첨부를 남기니(`left`), 이 화면이 치운다. 보내기가 늦게 닿으면 그 앞에 이미 치웠다."""
    o = _world(TWO + """
      A.pick('x'); A.pick('y'); await run(3000); A.f.splice(1, 1); A.S.picked(); A.S.changed(); var back = A.back; A.back = function(r){ back(r); o.left = srv.st.f.map(function(x){ return x.name; }); };
      A.mail(%d); await run(5000); o.v = [A.names(), B.names(), srv.st.f]; o.went = srv.went;""" % lag)
    assert o["left"] == left and o["went"] == [["x"]] and o["v"] == [[], [], []]


def test_text_left_in_the_field_is_new_when_another_text_went_with_its_key():
    """글이 글 칸에 남은 채 나가다 「그 열쇠로는 다른 글이 나갔다」고 거절됐다 — 맞춘 판이 그 글 그대로면 안 고친 것이라, 비워진 관제소를 따라 글이 사라진다."""
    o = _world(TWO + """
      A.set('가'); await run(3000); B.set('나다'); B.mail(300); o.r = await A.stay(1000); await run(4000); o.v = [A.ta.value, B.ta.value, srv.st.t]; o.log = srv.log;""")
    assert o["r"][1]["same"] is False and o["v"] == ["가"] * 3 and o["log"] == ["나다"]


def test_text_replaced_by_the_press_does_not_come_back_as_a_loser():
    """남이 쓴 글을 고쳐 곧바로 눌렀다. 가는 동안 관제소가 고치기 전 글로 또 답해도 그것은 이 누름이 갈음한 글이다 — 이어 친 글이 진 글로 밀어 두지 않는다."""
    o = _world(TWO + """
      B.set('가'); await run(3000); B.pick('큰 것', 9999); await run(600); A.set('가나'); A.mail(4000); A.set('다음'); await run(3000); o.mid = [A.ta.value, srv.st.t, srv.st.alt]; await run(6000);
      o.v = [A.ta.value, B.ta.value, srv.st.t]; o.alt = srv.st.alt; o.log = srv.log;""")
    assert o["mid"][::2] == ["다음", None] and o["v"] == ["다음"] * 3 and o["alt"] is None and o["log"] == ["가나"]


def test_news_of_files_does_not_make_the_followed_text_ones_own():
    """말풍선이 첨부를 싣고 가는 동안 다른 화면이 글을 쳤고, 이 화면이 못 올린 파일의 소식을 알렸다 — 그 글은 여전히 관제소와 같다. 제가 고친 것으로 알면 말풍선의
    첨부를 뺀 채 또 올려 관제소에서 지운다."""
    o = _world(TWO + """
      A.pick('x'); await run(3000); var r = A.mail(); B.set('가'); await run(3000); o.seen = [A.ta.value, A.names()]; var n = A.posts; A.pick('z', 9999); await run(3000);
      o.st = [srv.st.t, srv.st.f.map(function(x){ return x.name; })]; o.posts = A.posts - n; o.dirty = A.S.dirty();""")
    assert o["seen"] == ["가", []] and o["st"] == ["가", ["x"]] and o["posts"] == 1 and o["dirty"] is False


def test_press_before_the_first_state_says_nothing_of_what_it_saw():
    """새로 연 화면이 첫 상태를 받기 전에 전에 보낸 것과 같은 말을 눌렀다. 본 판을 0 이라 적으면 이미 나간 글이라며 사라진다. 저장소에서 되살린 판은 정말 본
    것이라 싣는다 — 안 실으면 그 뒤에 다른 화면이 이어 쓴 글을 비운다."""
    o = _world("""
      var st = {v: null}, B = screen('desk'), A; await run(200); B.set('응'); await B.send(); await run(1000);
      A = screen('phone', {store: st}); A.set('응'); o.r = A.mail(5).fields; await run(3000); o.log = srv.log.slice(); o.v = [A.ta.value, B.ta.value];
      A.set('가'); await run(3000); A.close(); B.set('가 이어 쓴 글'); await run(3000);
      A = screen('phone', {store: st}); A.set('가 나'); o.dv = A.mail(5).fields.dv; await run(5000); o.st = srv.st.t; o.two = srv.log.slice(2);""")
    assert "dv" not in o["r"] and o["log"] == ["응", "응"] and o["v"] == ["", ""]
    assert o["dv"] and o["st"] == "가 이어 쓴 글" and o["two"] == ["가 나"]


def test_full_slots_are_not_hammered_and_hidden_screens_rest():
    o = _world(TWO + """
      B.full = true; await run(20000); B.gets = 0; await run(60000); o.full = B.gets; A.hide(true); await run(25000); A.gets = 0; await run(60000); o.hidden = A.gets;
      B.set('숨은 동안 쓴 글'); await run(3000); o.before = A.ta.value; A.hide(false); await run(500); o.back = A.ta.value;""")
    assert o.pop("full") <= 12 and o == {"hidden": 0, "before": "", "back": "숨은 동안 쓴 글"}


def test_screen_whose_first_state_came_from_an_upload_keeps_listening():
    """숨은 채 열린 창은 첫 상태를 못 받는다. 떠나며 올린 것의 답으로 처음 받아도, 그 뒤에 다른 화면이 고친 것을 듣는다."""
    o = _world("""
      var st = {v: null}, A = screen('desk', {store: st}), B = screen('phone'); await run(100); A.set('못 간 글'); A.mail(); await run(500); A.close();
      var C = screen('desk', {store: st}); C.hide(true); await run(3000); C.hide(true); await run(30); C.hide(false); await run(3000);
      o.c = C.ta.value; B.set(B.ta.value + ' 이어 쓴 글'); await run(6000); o.v = [C.ta.value, B.ta.value];""")
    assert o["c"] == "못 간 글" and o["v"] == ["못 간 글 이어 쓴 글"] * 2


def test_leaving_flushes_the_last_letters():
    o = _world(TWO + "A.set('남긴 글'); A.hide(true); await run(1000); o.v = B.ta.value;")
    assert o["v"] == "남긴 글"


def test_text_typed_again_beside_its_stuck_message_stays():
    """못 간 말풍선과 똑같은 말을 또 쳐서 올렸다 — 이제 관제소의 그 글은 다음 글이다. 판이 바뀌어도 말풍선의 것이라며 글 칸에서 걷지 않는다."""
    o = _world(TWO + """
      A.set('응'); await run(3000); A.mail(); await run(1000); o.hid = A.ta.value; A.set('응'); await run(3000); B.pick('z', 9999); await run(3000); o.v = [A.ta.value, B.ta.value, srv.st.t]; o.seen = A.seen;""")
    assert o["hid"] == "" and o["seen"] == ["desk big z"] and o["v"] == ["응"] * 3


def test_old_copy_of_a_stuck_message_stays_hidden_after_the_next_text():
    """못 간 말풍선 뒤에 다른 글을 쳐서 올렸다 — 그 뒤에 다른 화면이 말풍선의 글을 되살려 올려도 이 화면의 글 칸에 또 서지 않는다."""
    o = _world(TWO + """
      A.set('하나'); await run(3000); var r = A.mail(); await run(1000); A.set('둘'); await run(3000); A.set(''); await run(3000); B.set('하나'); await run(3000); o.a = A.ta.value; o.st = srv.st.t;
      A.back(r); await run(3000); o.v = [A.ta.value, B.ta.value, srv.st.t]; o.log = srv.log;""")
    assert o["a"] == "" and o["st"] == "하나" and o["v"] == ["", "", ""] and o["log"] == ["하나"]


@pytest.mark.parametrize("before,sent,after", [("", "abc", "abc"), ("네 ", "네 그렇게 해", "네 ")])
def test_text_equal_to_an_unfinished_message_goes_up_once(before, sent, after):
    """못 간 말풍선이나 아직 올라가는 말풍선의 글과 같은 글을 다시 친다 — 그 글은 이 화면이 새로 올린 것이라 가리지 않고, 한 번만 올린다."""
    o = _world(TWO + f"""
      if ({json.dumps(before)}) {{ A.set({json.dumps(before)}); await run(1000); }} A.set({json.dumps(sent)}); await run(3000); var r = A.mail(); await run(3000);
      var n = A.posts; A.set({json.dumps(after)}); await run(10000); o.posts = A.posts - n; o.v = [A.ta.value, B.ta.value, srv.st.t, srv.st.alt];""")
    assert o["posts"] <= 2 and o["v"] == [after, after, after, None]


def test_answers_that_change_nothing_do_not_loop():
    """막이 — 관제소가 무엇이라 답하든 답을 받자마자 또 올리지 않는다."""
    o = _world(TWO + """
      write = function(d){ srv.st.rev = d.rev + 1; return [200, {ok: true, rev: srv.st.rev, k: srv.st.k, gone: ['d00000000000000ff']}]; };
      A.api.get = function(){ return {t: 'x', s: '', f: [{id: 'd00000000000000ff'}]}; }; A.S.changed(); await run(10000); o.posts = A.posts;""")
    assert o["posts"] <= 15


def test_refused_loser_stays_on_this_device():
    """진 글에 비밀값이 있다 — 이긴 글만 다시 올라가고, 진 글은 이 기기의 한 줄에 남아 다음 변화와 새로 읽기를 견딘다."""
    o = _world(TWO + """
      A.set('긴 글 SECRET 뒤'); await run(3000); B.set('폰 글'); await run(5000);
      o.one = [A.ta.value, B.ta.value, srv.st.t, srv.st.alt, srv.st.held, /비밀값/.test(A.slot.innerHTML), /긴 글 SECRET 뒤/.test(A.slot.innerHTML), B.slot.innerHTML];
      var n = A.posts; await run(20000); o.again = A.posts - n;
      B.set('폰 글 더'); await run(5000); o.two = [A.ta.value, srv.st.t, srv.st.alt, /긴 글 SECRET 뒤/.test(A.slot.innerHTML)];
      B.set(''); await run(5000); o.empty = [A.ta.value, /긴 글 SECRET 뒤/.test(A.slot.innerHTML)];
      var st = A.store; A.close(); A = screen('phone', {store: st}); await run(5000); o.reload = [A.ta.value, srv.st.t, srv.st.alt, /긴 글 SECRET 뒤/.test(A.slot.innerHTML)];
      A.tap('join'); await run(3000); o.joined = [A.ta.value, B.ta.value, /비밀값/.test(A.slot.innerHTML)]; A.set(''); await run(3000); A.tap('drop'); await run(1000); o.dropped = [A.slot.innerHTML, st.v];""")
    assert o["one"] == ["폰 글", "폰 글", "폰 글", None, False, False, True, ""] and o["again"] == 0
    assert o["two"] == ["폰 글 더", "폰 글 더", None, True] and o["empty"] == ["", True]
    assert o["reload"] == ["", "", None, True]
    assert o["joined"] == ["긴 글 SECRET 뒤", "", True] and o["dropped"] == ["", None]


@pytest.mark.parametrize("answer", ["[200, {held: 'rules', rev: srv.st.rev, k: srv.st.k}]", "[400, {error: '꼴이 틀리다'}]"])
def test_loser_refused_for_another_reason_stays_too(answer):
    o = _world(TWO + """
      A.set('공통'); await run(3000); var real = write; write = function(d){ return d.alt ? %s : real(d); };
      A.on = false; A.set('공통 폰에서 끊긴 채 친 글'); await run(100); B.set('공통 데스크톱'); await run(3000); A.on = true; await run(40000);
      o.v = [A.ta.value, srv.st.t, srv.st.alt, /끊긴 채 친 글/.test(A.slot.innerHTML), /비밀값/.test(A.slot.innerHTML)];
      B.set('공통 데스크톱 더'); await run(5000); o.w = [A.ta.value, /끊긴 채 친 글/.test(A.slot.innerHTML)];""" % answer)
    assert o == {"v": ["공통 데스크톱", "공통 데스크톱", None, True, False], "w": ["공통 데스크톱 더", True]}


def test_loser_not_yet_uploaded_survives_a_reload():
    o = _world(TWO + """
      A.set('공통'); await run(3000); A.on = false; A.set('공통 폰에서 끊긴 채 친 글'); await run(3000); B.set('공통 데스크톱'); await run(3000);
      A.on = true; while (A.ta.value !== '공통 데스크톱') await run(10); o.up = srv.st.alt; var st = A.store; A.close();
      A = screen('phone', {store: st}); await run(5000); o.v = [A.ta.value, srv.st.t, srv.st.alt && srv.st.alt.t];""")
    assert o == {"up": None, "v": ["공통 데스크톱", "공통 데스크톱", "공통 폰에서 끊긴 채 친 글"]}


def test_hidden_screen_does_not_retry_and_goes_on_when_back():
    o = _world(TWO + """
      A.set('x'); A.on = false; await run(1000); A.hide(true); await run(60000); A.posts = A.gets = 0; await run(600000); o.hidden = [A.posts, A.gets];
      A.on = true; await run(60000); o.still = B.ta.value; A.hide(false); await run(1000); o.back = B.ta.value;
      A.hide(true); A.posts = A.gets = 0; B.set('x y'); await run(60000); A.S.hint(srv.st.rev); await run(60000); o.idle = [A.posts, A.gets];""")
    assert o == {"hidden": [0, 0], "still": "", "back": "x", "idle": [0, 0]}


def test_flow_answers_do_not_shorten_the_rest():
    """초안 자리만 답이 없고 대화 흐름은 도는 동안 — 흐름이 답할 때마다 다시 올리면 쉬는 간격이 없어진다."""
    o = _world(TWO + "A.mute = true; A.set('x'); await run(1000); var n = A.posts, g = A.gets; for (var i = 0; i < 60; i++) { A.S.look(); await run(1000); } o.n = [A.posts - n, A.gets - g];")
    assert o["n"][0] <= 5 and o["n"][1] <= 13                       # 5·10·20·30초, 따로 거는 요청은 5초에 하나


def test_console_whose_clock_went_back_is_followed():
    """시계가 느린 PC 로 옮긴 관제소 — 기기가 아는 판이 더 높다. 갓 물어 받은 답이 낮으면 관제소가 맞다."""
    o = _world("""
      srv.st = {rev: clock, k: key(), t: '새 글', s: '', f: [], alt: null, held: false, at: clock, kind: 'phone'};
      var A = screen('desk', {store: {v: JSON.stringify({t: '글', at: 1, r: clock + 5000000, g: JSON.stringify(['글', '', []]), k: 'x'})}});
      await run(10000); o.gets = A.gets; o.t = A.ta.value; A.set('새 글 더'); await run(3000); o.s = srv.st.t; o.posts = A.posts;
      A.S.hint(srv.st.rev + 9000000); srv.st.t = '또 새 글'; bump(); await run(3000); A.S.hint(srv.st.rev); await run(3000); o.u = A.ta.value;""")
    assert o["gets"] <= 4 and o["t"] == "새 글" and o["s"] == "새 글 더" and o["posts"] == 1 and o["u"] == "또 새 글"


def test_leaving_during_an_upload_still_sends_the_last_letters():
    """앞 올리기가 서버에 못 닿고 창이 닫힌다 — 그 뒤에 친 글자까지 한 번 보낸다. 가려지며 이미 보냈으면 닫힐 때 또 보내지 않는다."""
    o = _world(TWO + """
      A.set('앞'); await run(3000); var real = A.fetch, bodies = [], dead = new Promise(function(){});
      A.lose = true; A.set('앞부분'); await run(710); A.lose = false; var n = A.posts; A.set('앞부분과 뒤'); A.fire('visibilitychange'); A.hide(true); A.fire('pagehide'); A.dead = true; await run(1000);
      o.n = A.posts - n; o.keep = A.last.keepalive === true; o.b = B.ta.value;""")
    assert o == {"n": 1, "keep": True, "b": "앞부분과 뒤"}


def test_time_of_typing_is_not_the_time_of_saving():
    """맞추느라 저장소에 다시 적은 때를 친 때로 읽으면, 새로 읽은 창의 옛 글이 다른 기기에서 나중에 친 글을 이긴다."""
    o = _world(TWO + """
      A.set('공통'); await run(3000); A.on = false; A.set('공통 먼저 친 것'); await run(20000); B.set('공통 나중에 친 것'); await run(3000);
      A.api.save(); var st = A.store; A.close(); await run(1000); st.v = JSON.stringify(Object.assign(JSON.parse(st.v), {at: clock}));
      A = screen('phone', {store: st}); await run(8000); o.v = [A.ta.value, srv.st.t, srv.st.alt && srv.st.alt.t];""")
    assert o["v"] == ["공통 나중에 친 것", "공통 나중에 친 것", "공통 먼저 친 것"]


def test_letters_being_composed_are_kept_when_a_stale_composition_is_overtaken():
    """조합을 연 채 10초를 손이 없으면 받은 글을 넣는다 — 조합 중이던 글자도 글 칸의 값이라, 이긴 글이 품거나 따로 남는다."""
    o = _world(TWO + """
      B.set('가'); await run(3000); A.fire('compositionstart'); A.set('가한'); A.on = false; await run(200); B.set('가 저쪽에서 더'); A.on = true; await run(700); o.during = A.ta.value;
      await run(15000); o.v = [A.ta.value, srv.st.t, srv.st.alt && srv.st.alt.t];""")
    assert o["during"] == "가한" and o["v"][0] == o["v"][1] and "가한" in (o["v"][0], o["v"][2]) and "가 저쪽에서 더" in (o["v"][0], o["v"][2])


def test_merged_attachments_do_not_pass_the_limit():
    """두 기기의 첨부를 합치면 20개를 넘는다 — 넘으면 관제소가 글째 거절한다. 이 기기가 더한 것을 덜고, 원본이 있으면 파일로 돌려 둔다."""
    o = _world(TWO + """
      for (var i = 0; i < 18; i++) { srv.files['d00000000000001' + (10 + i)] = 1; A.f.push({id: 'd00000000000001' + (10 + i), name: 'a' + i}); } A.S.changed(); await run(3000);
      B.on = false; for (i = 0; i < 4; i++) { var id = 'd00000000000002' + (10 + i); srv.files[id] = 1; B.f.push({id: id, name: 'b' + i}); B.blobs[id] = {name: 'b' + i, size: 5}; } B.set('글'); await run(100);
      A.f.push({id: 7, name: 'c'}); A.S.changed(); await run(3000); B.on = true; await run(40000);
      o.v = [srv.st.f.length, srv.st.t, A.ta.value, A.f.length, B.f.length, B.files.map(function(f){ return f.name; }).sort()]; o.posts = B.posts;""")
    assert o["v"] == [20, "글", "글", 20, 20, ["b1", "b2", "b3"]] and o["posts"] <= 12


def test_busy_press_gives_the_text_back_and_empties_once_the_other_message_landed():
    o = _world(TWO + """
      A.set('같은 글'); await run(3000); srv.busy = true; A.mail(50); await run(1000); o.held = [A.ta.value, B.ta.value]; srv.busy = false; B.mail(5); await run(3000);
      o.v = [A.ta.value, B.ta.value, srv.log, srv.st.t, srv.st.alt];""")
    assert o == {"held": ["같은 글", "같은 글"], "v": ["", "", ["같은 글"], "", None]}


def test_keyless_press_answered_spent_does_not_bring_the_text_back():
    """첫 올리기의 답이 오기 전에 눌렀는데 그 글을 다른 기기가 먼저 보냈다 — 같은 글이라 돌려주지 않는다."""
    o = _world(TWO + """
      A.slow = 5000; A.set('빠른 글'); await run(1500); B.mail(5); A.mail(400); await run(9000);
      o.v = [A.ta.value, B.ta.value, srv.log, srv.st.t, srv.st.alt];""")
    assert o["v"] == ["", "", ["빠른 글"], "", None]


@pytest.mark.parametrize("seed", [3, 19, 151, 2027])
def test_random_walks_with_files_lose_none_and_send_none_twice(seed):
    """파일을 붙이고 빼고, 올리는 중에 보내고 새로 읽고 끊긴다(커서 안 올리는 것도 섞인다). 멎으면 올라간 첨부는 어느 창이나 관제소와 같고, 붙인 파일은 글 칸이나 보낸 글에
    있고, 두 글에 실린 파일이 없다. 안 간 말풍선에 든 새 파일은 새로 읽으면 전부터 안 남으니 뺀다. 「다른 기기에서 보냈거나 지운 글」이라며 돌려받은 것을 사람이 다시 누른 것도 뺀다."""
    o = _world(r"""
      var seed = %SEED%; function rnd(n){ seed = (seed + 0x6D2B79F5) | 0; var t = Math.imul(seed ^ seed >>> 15, 1 | seed); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) % n; }
      o.bad = []; o.most = 0; o.sent = o.up = o.gave = o.part = 0;
      for (var round = 0; round < 40; round++) {
        reset(); srv.files = {};
        var st = {v: null}, pst = {v: null}, gave = [], out = [], S = [screen('phone', {store: pst}), screen('desk', {store: st}), screen('desk', {store: st})], names = [], stuck = [], t0 = clock, reqs = 0, ups = 0; await run(200);
        function told(X){ X.upMs = [100, 1500, 6000][rnd(3)]; X.gave = function(t, l){ o.gave++; l.forEach(function(x){ gave.push(x.name); }); }; X.tore = function(l){ l.forEach(function(x){ gave.push(x.name); }); }; }
        S.forEach(told);
        for (var i = 0; i < 30; i++) {
          var n = rnd(3), X = S[n], w = round + '.' + i, what = rnd(20), any = X.ta.value || X.f.length || X.files.length;
          if (what < 17 && X.doc.hidden) X.hide(false);
          if (what < 3) X.set(X.ta.value + '<' + w + '>');
          else if (what < 8) { names.push(w); X.pick(w, rnd(5) ? 10 : 9999); }
          else if (what < 9) {
            var k = rnd(X.f.length + X.files.length + 1), x = k < X.f.length ? X.f.splice(k, 1)[0] : X.files.splice(k - X.f.length, 1)[0];
            if (x) { out.push(x.name); X.box(); X.S.picked(); X.S.changed(); }
          }
          else if (what < 11 && any) X.mail([5, 400, 3000][rnd(3)]);
          else if (what < 12 && any) stuck.push([X, X.mail()]);
          else if (what < 14) { X.on = !X.on; if (X.on) X.fire('online'); }
          else if (what < 17) {
            await run([0, 0, 4000][rnd(3)]); reqs += X.posts + X.gets; ups += X.ups; X.close();
            Object.keys(X.pend).forEach(function(k){ X.pend[k].files.forEach(function(f){ out.push(f.name); }); }); stuck = stuck.filter(function(x){ return x[0] !== X; });
            S[n] = n ? screen('desk', {store: st}) : screen('phone', {store: pst}); told(S[n]);
          }
          else if (what < 19) X.hide(true);
          else X.S.look();
          await run([30, 200, 900, 2600][rnd(4)]);
        }
        S.forEach(function(X){ X.on = true; X.fire('online'); if (X.doc.hidden) X.hide(false); }); await run(3000);
        stuck.forEach(function(x){ x[0].back(x[1]); });
        await run(120000);
        S.forEach(function(X){ reqs += X.posts + X.gets; ups += X.ups; });
        var ids = P.ids(srv.st.f).sort().join(), v = S.map(function(X){ return P.ids(X.f).sort().join(); }), here = S.reduce(function(l, X){ return l.concat(X.names().map(function(x){ return x.replace('+', ''); })); }, []), went = [].concat.apply([], srv.went);
        var lost = names.filter(function(x){ return out.indexOf(x) < 0 && here.indexOf(x) < 0 && went.indexOf(x) < 0; }), twice = went.filter(function(x, i){ return went.indexOf(x) < i && gave.indexOf(x) < 0; });
        var per = reqs / ((clock - t0) / 1000); o.most = Math.max(o.most, per); o.sent += went.length; o.up += ups; S.forEach(function(X){ X.close(); });
        if (v.some(function(x){ return x !== ids; }) || lost.length || twice.length || per > 2 || ups > names.length * 6) o.bad.push([round, v, ids, lost, twice, srv.went, per, ups]);
      }""".replace("%SEED%", str(seed)))
    assert o["bad"] == [], len(o["bad"])
    assert o["sent"] > 100


# 6068 은 합치지 못한 판을 되풀이해 받던 것, 6226 은 남의 글로 갈리기 앞의 꼴을 제 말풍선의 글로 알던 것, 8164 는 가는 중인 보내기가 비울 글을 진 글에서 던 것, 9051 은
# 첫 상태를 올리기의 답으로 받은 화면이 듣지 않던 것, 9196 은 글 칸이 품었다고 관제소의 진 글을 던 것을 낸다
@pytest.mark.parametrize("seed, late", [(7, 0), (11, 0), (2026, 0), (6068, 0), (6226, 0), (8164, 0), (9051, 0), (9196, 0), (7, 1), (11, 1), (2026, 1), (20851, 1)])
def test_random_walks_converge_and_lose_nothing(seed, late):
    """아무렇게나 친 뒤 멎으면 모든 창과 서버가 같고, 친 낱말은 글 칸이나 진 글이나 보낸 글 어딘가에 있고, 두 번 나간 글이 없다. 폰 하나와 같은 기기의
    데스크톱 창 둘이다. 답을 안 기다리는 보내기, 못 가고 남았다 나중에 가는 보내기, 숨었다 돌아오기, 새로 읽기(못 간 말풍선째), 끊김이 섞인다. 요청 수에도
    상한이 있다. 두 번 나간 것은 앞서 나간 것과 똑같은 글이다(낱말은 모두 다르다) — 「다른 기기에서 보냈거나 지운 글」이라며 돌려받은 글을 사람이
    다시 누른 것은 뺀다. `late` 면 새로 읽은 창의 절반은 다 실리기 전에 친 글을 안고 뜬다(이슈 #20851). `part` 는 앞서 나간 글의 토막만 든 글의 수다(못 간 말풍선 곁에서 그 글을 이어 써 보낸 뒤 사람이 말풍선도 다시 보냈다)."""
    o = _world(r"""
      var seed = %SEED%; function rnd(n){ seed = (seed + 0x6D2B79F5) | 0; var t = Math.imul(seed ^ seed >>> 15, 1 | seed); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) % n; }
      function wordsOf(t){ return t.match(/<[\d.]+>/g) || []; }
      o.bad = []; o.most = 0; o.gave = 0; o.part = 0;
      for (var round = 0; round < 40; round++) {
        reset();
        var st = {v: null}, pst = {v: null}, gave = [], S = [screen('phone', {store: pst}), screen('desk', {store: st}), screen('desk', {store: st})], words = [], stuck = [], t0 = clock, reqs = 0; await run(200);
        function told(X){ X.gave = function(t){ gave.push(t); o.gave++; }; }
        S.forEach(told);
        for (var i = 0; i < 30; i++) {
          var n = rnd(3), X = S[n], w = '<' + round + '.' + i + '>', what = rnd(20);
          if (what >= 14 && X.doc.hidden) X.hide(false);
          if (what < 11) { if (X.doc.hidden) X.hide(false); words.push(w); X.set(X.ta.value + w); }
          else if (what < 13 && X.ta.value && !X.doc.hidden) X.mail([5, 400, 3000][rnd(3)]);
          else if (what < 14 && X.ta.value && !X.doc.hidden) stuck.push([X, X.mail()]);
          else if (what < 16) X.hide(true);
          else if (what < 17) X.on = !X.on;
          else if (what < 18) {
            await run(4000); reqs += X.posts + X.gets; X.close(); stuck = stuck.filter(function(x){ return x[0] !== X; });
            var e = '%LATE%' === '1' && rnd(2) ? '<' + round + '.' + i + '.9>' : ''; if (e) words.push(e);
            S[n] = n ? screen('desk', {store: st, late: e}) : screen('phone', {store: pst, late: e}); told(S[n]);
          }
          else if (what < 19) X.S.look();
          await run([30, 200, 900, 2600][rnd(4)]);
        }
        S.forEach(function(X){ X.on = true; if (X.doc.hidden) X.hide(false); }); await run(3000);
        stuck.forEach(function(x){ x[0].back(x[1]); });
        await run(60000);
        S.forEach(function(X){ reqs += X.posts + X.gets; X.gets = X.posts = 0; });
        var all = S[0].ta.value + ' ' + (srv.st.alt ? srv.st.alt.t : '') + ' ' + srv.log.join(' ');
        var lost = words.filter(function(w){ return all.indexOf(w) < 0; }), v = S.map(function(X){ return X.ta.value; });
        var twice = srv.log.filter(function(t, i){ return srv.log.indexOf(t) < i && gave.indexOf(t) < 0; });
        srv.log.forEach(function(t, i){ var was = srv.log.slice(0, i).join(' '); if (srv.log.indexOf(t) === i && wordsOf(t).every(function(w){ return was.indexOf(w) >= 0; })) o.part++; });
        var per = reqs / ((clock - t0) / 1000); o.most = Math.max(o.most, per); S.forEach(function(X){ X.close(); });
        if (v.some(function(x){ return x !== srv.st.t; }) || lost.length || twice.length || per > 2) o.bad.push([round, v, srv.st.t, srv.st.alt && srv.st.alt.t, lost, twice, srv.log, per]);
      }""".replace("%SEED%", str(seed)).replace("%LATE%", str(late)))
    assert o["bad"] == [], len(o["bad"])


# ── 첨부 ──
def test_picked_files_go_up_one_by_one_and_show_on_the_other_screen():
    o = _world(TWO + """A.pick('a'); A.pick('b'); A.pick('c'); await run(150); o.mid = [A.ups, A.names()]; await run(1500);
      o.end = [A.ups, A.names(), B.names(), A.kept.length, B.seen]; B.f = B.f.slice(1); B.api.save(); B.S.changed(); await run(1500); o.cut = [A.names(), B.names(), A.ups];""")
    assert o["mid"] == [2, ["a", "+b", "+c"]] and o["end"] == [3, ["a", "b", "c"], ["a", "b", "c"], 3, []]
    assert o["cut"] == [["b", "c"], ["b", "c"], 3]


@pytest.mark.parametrize("answer,size,mb,want,ups", [
    ("null", 5000, 1000, "big", 0), ("null", 5, 0, "big", 0), ("[200, {held: 'big'}]", 5, 1000, "big", 1), ("[200, {held: 'secret'}]", 5, 1000, "secret", 1),
    ("[200, {held: 'full'}]", 5, 1000, "fail", 1), ("[400, {error: 'x'}]", 5, 1000, "fail", 1),
])
def test_file_that_cannot_go_up_stays_here_and_the_other_screen_knows(answer, size, mb, want, ups):
    """올린 뒤에도 하루 가까이 이 기기의 것으로 보이고, 되풀이해 올리지 않는다."""
    o = _world(f"var A = screen('phone', {{max: {mb}}}), B = screen('desk'); await run(100); A.answer = function(){{ return {answer}; }};"
               f"A.pick('v', {size}); await run(3000); o.a = [A.names(), B.names(), B.seen, A.ups]; await run(600000); o.late = [B.seen, A.ups, srv.news];"
               "A.files = []; A.S.picked(); await run(2000); o.gone = B.seen;")
    assert o["a"] == [["+v"], [], [f"phone {want} v"], ups] and o["late"] == [[f"phone {want} v"], ups, 1 if ups == 0 else o["late"][2]] and o["gone"] == []
    assert o["late"][2] <= 2


def test_long_upload_keeps_saying_so_and_a_dead_one_disappears():
    o = _world("""var A = screen('phone', {max: 1e9}), B = screen('desk'); await run(100); A.upMs = 200000; A.pick('v', 1e7); await run(2000); o.a = B.seen; o.own = A.seen; await run(150000); o.long = [B.seen, srv.news <= 9, B.gets <= 25]; A.on = false; await run(90000); o.dead = B.seen;""")
    assert o == {"own": [], "a": ["phone up v"], "long": [["phone up v"], True, True], "dead": []}


def test_unreachable_upload_waits_and_goes_again():
    o = _world(TWO + """A.on = false; A.pick('v'); await run(20000); o.n = A.ups; A.on = true; A.fire('online'); await run(40000); o.a = [A.names(), B.names()];
      A.answer = function(){ return [500, {error: 'x'}]; }; A.pick('w'); await run(60000); o.bad = [B.seen, A.names()];""")
    assert o["n"] <= 4 and o["a"] == [["v"], ["v"]] and o["bad"] == [["phone fail w"], ["v", "+w"]]


def test_too_many_merged_attachments_do_not_stop_the_text():
    """합쳐서 20개를 넘으면 이 화면이 원본을 든 만큼 도로 파일로 둔다. 원본이 없어 못 덜면 넘친 것만 이 화면에 남고, 까닭이 서고, 글은 계속 맞는다."""
    o = _world(TWO + """var line = function(X){ return X.slot.innerHTML; }; A.on = false; for (var i = 0; i < 12; i++) B.pick('b' + i); await run(8000); A.blobs = {}; for (i = 0; i < 12; i++) A.f.push({id: 100 + i, name: 'a' + i}); A.S.changed(); A.on = true; await run(40000);
      A.set('폰에서 친 글'); await run(5000); B.set('데스크톱에서 친 글'); await run(5000); o.text = [A.ta.value, srv.st.t]; o.n = [A.f.length, srv.st.f.length, B.f.length]; o.line = line(A); A.posts = 0; await run(60000); o.posts = A.posts;
      A.f = A.f.slice(5); A.S.changed(); await run(3000); o.after = [A.f.length, srv.st.f.length, line(A)];
      B.pick('c0'); B.pick('c1'); await run(5000); o.full = [B.ups, B.files.length, /1개를 빼야/.test(line(B))]; B.f = B.f.slice(3); B.S.picked(); B.S.changed(); await run(5000); o.room = [B.files.length, line(B)];""")
    assert o["text"] == ["데스크톱에서 친 글"] * 2 and o["n"] == [24, 20, 20] and "4개를 빼야" in o["line"] and o["posts"] == 0
    assert o["after"] == [19, 19, ""] and o["full"] == [13, 1, True] and o["room"] == [0, ""]


@pytest.mark.parametrize("answer", ["[500, {error: 'x'}]", "[0, {}]"])
def test_failing_upload_stops_after_three_and_goes_on_when_someone_acts(answer):
    o = _world(TWO + """A.answer = function(){ return """ + answer + """; }; A.pick('v', 900); await run(3600000); o.n = [A.ups]; for (var i = 0; i < 50; i++) { A.set(A.ta.value + 'x'); await run(3000); } o.n.push(A.ups);
      A.fire('online'); await run(600000); o.n.push(A.ups); A.hide(true); await run(600000); o.n.push(A.ups); A.fire('online'); await run(60000); o.n.push(A.ups); A.hide(false); await run(600000); o.n.push(A.ups); A.answer = null; A.pick('w'); await run(60000); o.end = [A.ups, A.names(), B.seen];""")
    assert o["n"] == [3, 3, 4, 4, 4, 5] and o["end"] == [7, ["v", "w"], []]


def test_files_attached_before_hiding_finish_and_are_written_once():
    """데스크톱에서 붙이고 폰을 집는다 — 숨기 전에 붙인 파일은 끝까지 올라가고 그 번호를 한 번 적는다. 숨은 동안 다시 해 보지는 않는다."""
    o = _world(TWO + """
      A.upMs = 3000; A.set('글'); A.pick('a'); A.pick('b'); await run(1000); A.hide(true); await run(100); A.posts = 0; await run(20000); o.ok = [B.names(), A.ups, A.posts <= 2, B.ta.value]; A.posts = A.gets = 0; await run(600000); o.idle = [A.posts, A.gets];
      A.hide(false); await run(1000); A.pick('c'); await run(1000); A.hide(true); await run(100); A.mute = true; A.posts = 0; var n = A.ups; await run(600000); o.lost = [A.posts, A.ups - n];
      A.mute = false; A.hide(false); await run(5000); o.back = B.names(); A.pick('d'); await run(500); A.hide(true); A.on = false; n = A.ups; await run(600000); o.off = [A.ups - n, B.names().length]; A.on = true; A.hide(false); await run(30000); o.end = B.names();""")
    assert o["ok"] == [["a", "b"], 2, True, "글"] and o["idle"] == [0, 0]
    assert o["lost"] == [1, 0] and o["back"] == ["a", "b", "c"] and o["off"] == [0, 3] and o["end"] == ["a", "b", "c", "d"]


def test_press_cuts_the_upload_and_nothing_is_added_afterwards():
    """누른 파일은 폼에 실린다. 끊은 올리기가 서버에 닿았어도 글 칸에 다시 안 붙는다."""
    o = _world(TWO + """A.pick('v'); A.set('글'); await run(50); var r = A.S.press(); o.cut = A.cut; await run(3000); o.held = [A.names(), A.ups];
      A.files = []; A.S.picked(); A.set(''); A.S.done(r, 'sent'); await run(3000); o.sent = [A.names(), B.names(), A.ups];
      A.pick('w'); await run(50); r = A.S.press(); await run(500); A.S.done(r, 'back'); await run(3000); o.back = [A.names(), B.names(), A.ups];""")
    assert o == {"cut": 1, "held": [["+v"], 1], "sent": [[], [], 1], "back": [["w"], ["w"], 3]}


def test_original_is_dropped_only_after_the_draft_is_written_and_a_lost_one_goes_again():
    o = _world(TWO + """A.pick('v'); A.slow = 5000; await run(2000); o.before = [A.names(), A.kept]; await run(8000); o.after = [A.kept.length, B.names()]; A.slow = 0;
      srv.files = {}; A.set('글'); await run(1000); o.lost = A.names(); await run(20000); o.again = [A.names(), B.names(), A.ups];
      A.answer = null; var up = A.upload; A.upload = function(x){ return up(x).then(function(y){ srv.files = {}; return y; }); }; srv.files = {}; A.set('글 더'); await run(120000); o.loop = A.ups;""")
    assert o["before"] == [["v"], []] and o["after"] == [1, ["v"]]
    assert o["lost"] == ["+v"] and o["again"] == [["v"], ["v"], 2] and o["loop"] <= 9


def test_first_press_asks_when_the_other_screen_still_has_files():
    o = _world(TWO + """B.set('글'); A.upMs = 5000; A.pick('v'); await run(2000); var l = function(){ return /ask|첨부가 있다/.test(B.slot.innerHTML) ? B.slot.innerHTML.replace(/<[^>]*>/g, '') : ''; };
      o.mine = A.S.hasty(); o.first = [B.S.hasty(), l()]; await run(100); o.twice = B.S.hasty(); await run(1000); o.second = [B.S.hasty(), l()];
      o.asks = B.S.hasty(); B.set('글 더'); o.typed = l(); o.again = B.S.hasty(); await run(5000); o.landed = [l(), B.S.hasty(), B.names()];
      B.set(''); B.f = []; B.api.save(); B.S.changed(); await run(1000); A.pick('big', 9999); await run(2000); o.big = [B.S.hasty(), l()];""")
    up, big = "폰에서 올리는 중인 첨부가 있다. 한 번 더 누르면 빼고 보낸다", "폰에만 있는 첨부가 있다. 한 번 더 누르면 빼고 보낸다"
    assert o["mine"] is False and o["first"] == [True, up] and o["twice"] is True and o["second"] == [False, ""]
    assert o["asks"] is True and o["typed"] == "" and o["again"] is True and o["landed"] == ["", False, ["v"]] and o["big"] == [True, big]


def test_reopened_window_clears_the_news_of_the_window_it_took_over():
    """죽은 창의 파일 칸을 이어받은 창이 그 창의 소식을 걷는다 — 닫힌 사이 없어진 파일의 「폰에만 있다」가 하루 남지 않는다."""
    o = _world("""var ls = {}, LS = {getItem: function(k){ return k in ls ? ls[k] : null; }, setItem: function(k, v){ ls[k] = v; }};
      var A = screen('phone', {ls: LS, max: 0, win: '7:one'}), B = screen('desk'); await run(100); A.pick('v'); await run(2000); o.a = B.seen; A.on = false; A.fetch = null; A.S.stop();
      var C = screen('phone', {ls: LS, win: '7:two', heirs: ['7:one']}); await run(500); o.c = C.seen; await run(1500); o.b = B.seen; o.left = Object.keys(ups()).length; var n = C.posts; await run(30000); o.more = C.posts - n;""")
    assert o == {"a": ["phone big v"], "c": [], "b": [], "left": 0, "more": 0}


def test_other_window_of_the_same_device_shows_and_asks_about_files_it_does_not_hold():
    """파일의 주인은 창이다 — 같은 기기의 둘째 창도 첫 창이 올리는 중인 것을 보고, 거기서 보내면 묻는다. 제 소식으로 첫 창의 소식을 덮지도 않는다."""
    o = _world("""var ls = {}, LS = {getItem: function(k){ return k in ls ? ls[k] : null; }, setItem: function(k, v){ ls[k] = v; }};
      var A = screen('desk', {ls: LS, win: '7:one'}), B = screen('desk', {ls: LS, win: '7:two'}), C = screen('phone'); await run(100);
      A.upMs = 9000; A.pick('v'); await run(2500); o.b = [A.seen, B.seen, C.seen]; o.own = A.S.hasty(); o.ask = [B.S.hasty(), B.slot.innerHTML.replace(/<[^>]*>/g, '')];
      B.pick('big', 9999); await run(2500); o.both = [A.seen, B.seen, C.seen.slice().sort()]; await run(9000); o.done = [A.seen, B.seen, C.seen, A.names(), B.names()];""")
    v, big = "desk up v", "desk big big"
    assert o["b"] == [[], [v], [v]] and o["own"] is False
    assert o["ask"] == [True, "다른 창에서 올리는 중인 첨부가 있다. 한 번 더 누르면 빼고 보낸다"]
    assert o["both"] == [[big], [v], [big, v]] and o["done"] == [[big], [], [big], ["v"], ["v", "+big"]]


def test_repeated_press_carries_the_first_marks():
    o = _world(TWO + """A.set('글'); await run(1000); var r = A.S.press(); A.S.done(r, 'back'); var x = A.S.press(r.fields); A.S.done(x, 'back'); var y = A.S.press(); o.a = [x.fields.dn === r.fields.dn, x.fields.pn, x.k === r.k, y.fields.pn, y.fields.dn === r.fields.dn];""")
    assert o["a"] == [True, "1", True, "2", False]


# ── 대화 면에 묶은 꼴 — `web/sessionchat.js` 와 함께(DOM 과 가짜 요청은 `test_sentact_js` 의 것) ──
# 0ms 는 진짜 타이머로 도니(`test_sentact_js`) 지우는 것도 진짜여야 한다
_CLEAR = "var clearFake = fakeClearTimeout; fakeClearTimeout = function(t){ if (t && typeof t === 'object') clearTimeout(t); else clearFake(t); };\n"


def _chat(scenario):
    js = ("var window = {};\n" + sentact._EXT + sentact._CHAT + _CLEAR + sentact._WRAP % (ui.KBDBASE_JS + "\n" + ui.DRAFTSYNC_JS + "\n" + SRC) + r"""
      window.localStorage.key = function(i){ return Object.keys(ss)[i]; }; Object.defineProperty(window.localStorage, 'length', {get: function(){ return Object.keys(ss).length; }});
      function recs(){ return Object.keys(ss).filter(function(k){ return k.indexOf('talk:sent:7:') === 0; }).map(function(k){ return JSON.parse(ss[k]); }); }
      var ON = {attr: ' data-sync="1"'}, K = 'aaaaaaaaaaaaaaaaaaaa', K2 = 'bbbbbbbbbbbbbbbbbbbb';
      function loads(){ return calls.filter(function(c){ return !c.o.method && /flow/.test(c.url); }); }
      function drafts(m){ return calls.filter(function(c){ return /talk\/draft/.test(c.url) && !!c.o.method === !!m; }); }
      function d(c){ return JSON.parse(body(c).d); }
      function state(o){ return JSON.stringify(Object.assign({rev: 5, k: K, t: '', s: '', f: [], kind: 'desk', up: {}, alt: null, held: false, ago: 0}, o)); }
      function parts(x){ var o = {}; x.body.parts.forEach(function(p){ o[p[0]] = p[1]; }); return o; }
      async function start(st){ await open([], ON); await flush(); await reply(drafts()[0], 200, state(st)); }
      """ + "(async function(){\n" + scenario + "\n})().then(function(r){ console.log(JSON.stringify(r)); },"
          " function(e){ console.error(e && e.stack || e); process.exit(3); });")
    return _node(js)


def test_off_binds_nothing():
    r = _chat("""await open([], {attr: ' data-sync="0"'}); type('글'); await flush(); var x = send(), p = parts(x);
      return [drafts().length, !!q('.tk-dline'), Object.keys(p).sort(), last(loads()).url.indexOf('dv=')];""")
    assert r == [0, False, ["once", "sid", "text", "token"], -1]


def test_send_carries_the_five_fields_and_the_question_repeats_them():
    r = _chat("""var o = {}; await start({t: '저쪽에서 쓴 글', f: [{id: 'd0123456789abcdef', name: 'a.png', size: 9, img: true, type: 'image/png'}]});
      o.ta = TA.value; o.img = q('.tk-fk img').src; o.saved = saved(); var x = send(), p = parts(x);
      o.p = [p.draft, p.dv, p.pn, p.fids, p.dn.length, p.scr.length]; o.ta2 = TA.value; o.pend = pendLn().querySelector('.pf img').src || pendLn().innerHTML.indexOf('small=1') > 0; o.keep = [saved(), recs().length, recs()[0].t, recs()[0].f.length, recs()[0].p.dn === p.dn];
      x.out(); await x.fail(); tick(1100); await flush(); var y = last(xhrs), z = parts(y); o.again = [z.again, ['draft', 'dn', 'dv', 'scr', 'pn'].every(function(k){ return z[k] === p[k]; }), 'text' in z];
      await y.respond(200, {ok: true, state: 'sent', mid: 'm1'}); o.pull = last(drafts()).url; o.gone = [saved(), recs().length];
      type('다음'); var w = parts(send()); o.next = [w.pn, w.dn !== p.dn, w.scr === p.scr]; return o;""")
    assert r["ta"] == "저쪽에서 쓴 글" and r["img"] == "/issues/7/talk/draft/file/d0123456789abcdef?small=1"
    assert r["saved"]["r"] == 5 and r["saved"]["k"] == "a" * 20 and r["saved"]["f"][0]["size"] == 9
    assert r["p"] == ["a" * 20, "5", "1", "d0123456789abcdef", 20, 20] and r["ta2"] == "" and r["pend"] and r["keep"] == [None, 1, "저쪽에서 쓴 글", 1, True]
    assert r["again"] == ["1", True, False] and r["pull"].endswith("/talk/draft?rev=5") and r["gone"] == [None, 0] and r["next"] == ["2", True, True]


def test_spent_drops_the_text_only_when_the_server_says_it_is_the_same():
    """나간 글인지 화면이 짐작하지 않는다 — `same` 이 참일 때만 걷고, 없으면 글과 첨부를 돌려준다."""
    r = _chat("""var o = {}; await start({t: '같은 글'}); var x = send(); await x.respond(409, {error: '이미 보냈다', spent: true, same: true});
      o.same = [TA.value, !!pendLn(), saved(), recs().length, q('.sc-err').textContent]; await reply(last(drafts()), 200, state({rev: 9, k: K2, t: '글', f: [{id: 4, name: 'a'}]})); tick(3000); await flush();
      x = send(); type('다음'); await x.respond(409, {error: '이미 보냈다', spent: true}); o.other = [TA.value, chips(), !!pendLn(), saved().t, recs().length]; return o;""")
    assert r == {"same": ["", False, None, 0, "이미 보냈다"], "other": ["글\n다음", ["#4"], False, "글\n다음", 0]}


def test_gone_attachment_returns_the_text_without_it():
    r = _chat("""var A1 = 'd0123456789abcdef', B1 = 'd1123456789abcdef'; await start({t: '글', f: [{id: A1, name: 'a'}, {id: B1, name: 'b'}]});
      await send().respond(409, {error: '첨부가 없다', gone: [A1]}); return [TA.value, chips(), !!pendLn(), q('.sc-err').textContent];""")
    assert r == ["글", ["#d1123456789abcdef"], False, "첨부가 없다"]


def test_flow_carries_the_seen_version_and_its_answer_starts_a_fetch():
    r = _chat("""var o = {}; await start({t: '글'}); var c = last(loads()); o.dv = /dv=(\\d+)/.exec(c.url)[1];
      c.res({ok: false, status: 304, headers: {get: function(k){ return k === 'X-Draft' ? '8' : null; }}, text: function(){ return Promise.resolve(''); }}); await flush();
      o.pull = last(drafts()).url; o.next = /dv=(\\d+)/.exec(last(loads()).url)[1];
      await reply(last(drafts()), 200, state({rev: 8, t: '글 더'})); o.ta = TA.value; o.posts = drafts(true).length; return o;""")
    assert r["pull"].endswith("?rev=5") and r["next"] == "8" and r["ta"] == "글 더" and r["posts"] == 0


def test_kept_message_empties_only_after_the_answer():
    r = _chat("""var o = {}; await start({t: '나중에 볼 글'}); R.scApi.keepCompose(); await flush(); var c = last(posts()), p = {}; c.o.body.parts.forEach(function(x){ p[x[0]] = x[1]; });
      o.p = [p.draft, p.pn, p.when]; o.before = TA.value; await reply(c, 200, JSON.stringify({ok: true, state: 'kept'})); o.after = TA.value; await flush();
      o.pull = last(drafts()).url; await reply(last(drafts()), 200, state({rev: 9, k: K2})); tick(3000); await flush(); o.posts = drafts(true).length; return o;""")
    assert r["p"] == ["a" * 20, "1", "kept"] and r["before"] == "나중에 볼 글" and r["after"] == "" and r["posts"] == 0


def test_undone_message_goes_to_the_other_screens_with_its_swap():
    r = _chat("""await start({}); R.scApi; type('쓰던 것'); tick(800); await flush(); await reply(last(drafts(true)), 200, JSON.stringify({ok: true, rev: 6, k: K}));
      await open([{mid: 'm1', look: 'more', text: '앞 글'}], ON); await flush(); await reply(drafts()[0], 200, state({rev: 6, t: '쓰던 것'}));
      tap(btn('m1')); tap(menu('m1').querySelector('[data-sa=again]'), 300, 180); await flush();
      await reply(last(posts()), 200, JSON.stringify({ok: true, did: 'copy', text: '앞 글', files: [{id: 3, name: 'b.png', img: true}], swap: 'm1'}));
      tick(800); await flush(); var x = d(last(drafts(true))); return [x.t, x.s, x.f.map(function(f){ return f.id; }), x.rev, x.pn];""")
    assert r == ["앞 글\n쓰던 것", "m1", [3], 6, 0]


# ── 저장소는 되살리기에만 — `storage` 사건과 `visibilitychange` 를 진짜로 부른다 ──
_WINDOWS = r"""
      var o = {}, KEY = 'talk:draft:7', ls = {};
      window.addEventListener = function(t, f){ if (t === 'storage') ls.f = f; };
      /* 다른 창이 저장소에 적었다 */
      async function other(f){ var s = JSON.parse(ss[KEY] || '{"t":"","at":0}'); f(s); ss[KEY] = JSON.stringify(s); ls.f({key: KEY, newValue: ss[KEY]}); await flush(); }
      async function back(){ document.visibilityState = 'visible'; fire(document.body, 'visibilitychange'); await flush(); }
"""


def _windows(scenario):
    return _chat(_WINDOWS + scenario + "\nreturn o;")


@pytest.mark.parametrize("sync", [True, False])
def test_field_follows_the_store_only_when_sync_is_off(sync):
    """이을 때는 다른 창도 관제소를 거쳐 맞는다. 저장소의 옛 사본이 글 칸에 다시 서면 그 글을 잃거나 두 번 보낸다. 껐으면 전처럼 따른다."""
    r = _windows(("await start({rev: 5, t: '가'});" if sync else "await open([], {attr: ' data-sync=\"0\"'}); type('가');") + """
      await other(function(s){ s.t = '저쪽 창'; }); o.event = TA.value; await back(); o.back = TA.value; tick(5000); await flush(); o.posts = drafts(true).length; o.saved = saved().t;""")
    assert r == ({"event": "가", "back": "가", "posts": 0, "saved": "저쪽 창"} if sync else {"event": "저쪽 창", "back": "저쪽 창", "posts": 0, "saved": "저쪽 창"})


def test_window_takes_the_other_windows_text_as_a_loser_before_overwriting():
    r = _windows("""await start({rev: 5, t: '가'}); type('가나'); await other(function(s){ s.t = '저쪽 창'; s.r = 5; }); o.during = TA.value;
      type('가나다'); tick(800); await flush(); o.up = [d(last(drafts(true))).t, d(last(drafts(true))).alt.t]; o.lost = saved().a.o.t;""")
    assert r == {"during": "가나", "up": ["가나다", "저쪽 창"], "lost": "저쪽 창"}


def test_text_shared_into_the_store_goes_up_from_the_next_window():
    """폰의 공유(`web/share.js`)는 맞춘 표시를 남긴 채 글을 고친다 — 그 뒤에 여는 문서가 고친 글로 읽어 올린다. 열려 있던 창은 관제소를 거쳐 받는다."""
    r = _windows("""await start({rev: 5, t: '가'}); await other(function(s){ s.t = '가\\n공유한 글'; s.at = clock.t; delete s.e; }); tick(5000); await flush(); o.open = [TA.value, drafts(true).length];
      await open([], ON); await flush(); await reply(last(drafts()), 200, state({t: '가'})); o.t = TA.value; tick(1000); await flush(); o.up = drafts(true).map(function(c){ return [d(c).t, d(c).rev]; });""")
    assert r == {"open": ["가", 0], "t": "가\n공유한 글", "up": [["가\n공유한 글", 5]]}


def test_failed_messages_of_a_reload_all_come_back():
    """못 간 말풍선 둘과 치던 글 — 말풍선마다 제 기록이 있어 새로 읽어도 다 남는다. 관제소가 받았다는 글만 걷는다."""
    r = _chat("""var o = {}; await start({}); type('하나'); var x = send(); x.out(); type('둘'); var y = send(); y.out(); type('셋'); o.recs = recs().map(function(c){ return c.t; });
      await open([], ON); await flush(); o.here = TA.value; var l = posts().slice(-2); await reply(l[0], 200, JSON.stringify({mid: 'm1', state: 'sent'})); await reply(l[1], 409, JSON.stringify({unknown: true})); await flush();
      o.end = [TA.value, recs().length, saved().t]; return o;""")
    assert r == {"recs": ["하나", "둘"], "here": "하나\n둘\n셋", "end": ["둘\n셋", 0, "둘\n셋"]}


@pytest.mark.parametrize("sync", [True, False])
def test_text_typed_while_the_page_loads_follows_the_kept_one(sync):
    """남긴 글도, 그 첨부도, 친 글도 남고 바로 저장소에 적힌다. 남긴 글이 없으면 친 글 그대로다(이슈 #20851)."""
    r = _chat("""var o = {}, at = {attr: ' data-sync="%d"'}; await open([], Object.assign({late: '첫 글'}, at)); await flush(); o.alone = [TA.value, saved().t];
      var s = saved(); s.f = [{id: 'd0123456789abcdef', name: 'a.png', size: 9, img: true, type: 'image/png'}]; ss['talk:draft:7'] = JSON.stringify(s);
      await open([], Object.assign({late: '친 글'}, at)); await flush(); o.both = [TA.value, chips(), saved().t, saved().f.length]; return o;""" % sync)
    both = "첫 글\n\n친 글"
    assert r == {"alone": ["첫 글", "첫 글"], "both": [both, ["#d0123456789abcdef"], both, 1]}


def test_text_typed_while_loading_stays_when_the_kept_one_had_already_gone():
    """남긴 글이 답을 못 받은 보낸 글이었고 관제소는 받았다 — 그 글만 걷고 친 글은 둔다."""
    for sync in (1, 0):
        r = _chat("""var at = {attr: ' data-sync="%d"'}, o = {}; await open([], at); await flush(); type('보낸 글'); send().out();
          await open([], Object.assign({late: '친 글'}, at)); await flush(); o.here = TA.value;
          await reply(last(posts()), 200, JSON.stringify({mid: 'm1', state: 'sent'})); await flush(); o.end = TA.value; o.saved = saved().t; return o;""" % sync)
        assert r == {"here": "보낸 글\n\n친 글", "end": "친 글", "saved": "친 글"}, sync


@pytest.mark.parametrize("same, want", [(True, ["", 0]), (False, ["글", 0])])
def test_reloaded_message_answered_spent_is_dropped_only_when_the_same(same, want):
    """새로 읽은 뒤의 물음에 「이미 보냈다」가 왔다 — 정말 그 글이 나갔을 때만 글 칸에서 걷는다."""
    assert _chat("""await start({}); type('글'); send().out(); await open([], ON); await flush();
      await reply(last(posts()), 409, JSON.stringify({spent: true, same: %s, error: '이미 보냈다'})); await flush(); return [TA.value, recs().length];""" % json.dumps(same)) == want


def test_live_window_puts_its_message_record_back():
    r = _windows("""await start({t: '글'}); send(); var k = Object.keys(ss).filter(function(x){ return /^talk:sent:7:/.test(x); })[0], was = ss[k]; delete ss[k]; ls.f({key: k, newValue: null}); await flush();
      o.back = ss[k] === was; await last(xhrs).respond(200, {ok: true, state: 'sent', mid: 'm1'}); ls.f({key: k, newValue: null}); o.left = recs().length;""")
    assert r == {"back": True, "left": 0}


def test_reload_with_a_full_device_store_keeps_the_marks():
    """기기 저장소가 차서 글이 탭 저장소에 있다 — 새로 읽으며 옮길 때 표시를 잃으면 다른 데서 보낸 글을 새 글로 알고 다시 올린다."""
    r = _chat("""var o = {}, tab = {}, KEY = 'talk:draft:7'; window.localStorage.setItem = function(){ throw new Error('quota'); };
      window.sessionStorage = {getItem: function(k){ return k in tab ? tab[k] : null; }, setItem: function(k, v){ tab[k] = String(v); }, removeItem: function(k){ delete tab[k]; }};
      await start({rev: 5, t: '보낼 글'}); await open([], ON); await flush(); o.r = JSON.parse(tab[KEY]).r; await reply(last(drafts()), 200, state({rev: 9, k: K2, t: ''})); tick(3000); await flush();
      o.ta = TA.value; o.posts = drafts(true).length; return o;""")
    assert r == {"r": 5, "ta": "", "posts": 0}


def test_busy_answer_puts_the_text_back_in_the_field():
    r = _chat("""await start({t: '같은 글'}); await send().respond(409, {error: '다른 기기에서 보내는 중이다', busy: true});
      var a = [TA.value, !!pendLn(), saved().t, q('.sc-err').textContent]; tick(3000); await flush(); return a.concat(drafts(true).length);""")
    assert r == ["같은 글", False, "같은 글", "다른 기기에서 보내는 중이다", 0]


# ── 첨부가 대화 면에서 ──
_FILES = r"""
      var D1 = 'd0123456789abcdef', D2 = 'd1123456789abcdef';
      ON.attr = ' data-sync="1" data-sync-mb="30"';
      function ups(){ return calls.filter(function(c){ return /draft\/file$/.test(c.url); }); }
      function writes(){ return calls.filter(function(c){ return /talk\/draft$/.test(c.url) && c.o.method; }); }
      function moves(){ return calls.filter(function(c){ return /draft\/move$/.test(c.url); }); }
      async function up(c, id, name){ await reply(c, 200, JSON.stringify({ok: true, f: {id: id, name: name || 'a.png', size: 1000, img: true, type: 'image/png'}})); }
      async function wrote(o){ await reply(last(writes()), 200, JSON.stringify(Object.assign({ok: true, rev: 6, k: K}, o))); await release(); }
"""


def test_picked_file_goes_up_and_is_sent_by_its_number():
    r = _chat(_FILES + """var o = {}; await start({t: '글'}); pick(['a.png']); await flush(); await release();
      var box = function(){ var k = Object.keys(db); return k.length === 1 && /^7:[0-9a-f]{20}$/.test(k[0]) ? [db[k[0]].f.length, db[k[0]].up.length] : k; }; o.one = [ups().length, chips(), box(), last(ups()).o.body.parts.map(function(p){ return p[0]; })];
      await up(last(ups()), D1); await release(); o.up = [chips(), saved().f[0].src.indexOf('a.png|1000') === 0, box(), q('.tk-fk img').src];
      tick(800); await flush(); var x = d(last(writes())); o.w = [x.f[0].id, 'src' in x.f[0]]; await wrote(); o.safe = box();
      var y = send(), p = parts(y); o.send = [p.fids, 'img' in p, chips(), pendLn().querySelector('.pf img').getAttribute('src')]; return o;""")
    assert r["one"] == [1, ["a.png"], [1, 0], ["token", "f"]] and r["up"] == [["#d0123456789abcdef"], True, [0, 1], "blob:x"]
    assert r["w"] == ["d0123456789abcdef", False] and r["safe"] == []
    assert r["send"] == ["d0123456789abcdef", False, [], "blob:x"]


def test_send_during_the_upload_carries_the_file_itself():
    r = _chat(_FILES + """var o = {}; await start({t: '글'}); pick(['a.png', 'b.png']); await flush(); await up(ups()[0], D1); await release(); o.mid = [ups().length, chips()];
      var x = send(), p = parts(x); o.p = [p.fids, p.img, x.body.parts.filter(function(y){ return y[0] === 'img'; }).length]; await up(ups()[1], D2); await release();
      o.late = [chips(), ups().length]; await x.respond(400, {error: '안 된다'}); tap(pb()); tap(pendLn().querySelector('[data-sa=again]'), 300, 180); await flush(); o.back = [chips(), ups().length]; return o;""")
    assert r["mid"] == [2, ["b.png", "#d0123456789abcdef"]] and r["p"] == ["d0123456789abcdef", "b.png", 1]
    assert r["late"] == [[], 2] and r["back"] == [["b.png", "#d0123456789abcdef"], 3]


def test_reload_resumes_the_upload_and_does_not_repeat_a_finished_one():
    r = _chat(_FILES + """var o = {}; function left(){ Object.keys(ss).forEach(function(k){ if (/^talk:win:/.test(k)) delete ss[k]; }); }      /* 문서가 떠나며 표를 걷었다 */
      await start({t: '글'}); pick(['a.png', 'b.png']); await release(); left(); await start({t: '글'}); await release(); o.again = [chips(), ups().length];
      var k = Object.keys(db)[0], was = db[k]; await up(last(ups()), D1); await release(); await release(); left(); db = {}; db[k] = was; /* 저장소가 못 따라온 채 새로 읽었다 */
      await start({t: '글'}); await release(); o.once = [chips(), ups().length, q('.tk-fk img').src]; return o;""")
    assert r["again"] == [["a.png", "b.png"], 1], r
    assert r["once"] == [["b.png", "#d0123456789abcdef"], 1, "blob:x"]


def test_lost_file_goes_up_again_from_the_original():
    r = _chat(_FILES + """var o = {}; await start({t: '글'}); pick(['a.png']); await flush(); await up(last(ups()), D1); tick(800); await flush(); await wrote({gone: [D1]});
      o.lost = chips(); tick(6000); await flush(); await up(last(ups()), D2); await release(); o.again = [chips(), ups().length];
      await send().respond(409, {error: '첨부가 없다', gone: [D2]}); o.sent = [chips(), TA.value]; return o;""")
    assert r == {"lost": ["a.png"], "again": [["#d1123456789abcdef"], 2], "sent": [["a.png"], "글"]}


def test_question_after_a_reload_carries_the_same_press():
    r = _chat(_FILES + """var o = {}, five = ['draft', 'dn', 'dv', 'scr', 'pn', 'once']; await start({t: '글', f: [{id: D1, name: 'a'}]}); var x = send(), p = parts(x); x.out();
      await open([], ON); await flush(); var c = last(posts()), z = {}; c.o.body.parts.forEach(function(y){ z[y[0]] = y[1]; }); o.ask = [z.again, five.every(function(k){ return z[k] === p[k]; }), z.text, z.fids];
      o.here = [TA.value, chips()]; await reply(c, 400, '{}'); await flush(); var w = parts(send()); o.resend = [five.every(function(k){ return w[k] === p[k]; }), w.fids];
      await open([], ON); await flush(); await reply(last(posts()), 200, JSON.stringify({mid: 'm1', state: 'sent'})); o.got = [TA.value, chips()]; await reply(last(drafts()), 200, state({rev: 9, k: K2})); o.got.push(saved()); return o;""")
    assert r["ask"] == ["1", True, "글", "d0123456789abcdef"] and r["here"] == ["글", ["#d0123456789abcdef"]] and r["resend"] == [True, "d0123456789abcdef"]
    assert r["got"] == ["", [], None]


def test_first_press_with_files_elsewhere_sends_nothing():
    r = _chat(_FILES + """var o = {}; await start({t: '글', up: {other: {kind: 'phone', ago: 0, l: [{name: '<b>.mp4', size: 88080384, why: 'big'}, {name: 'c.png', size: 5, why: 'up'}]}}});
      o.chips = R.querySelectorAll('.tk-faway').map(function(x){ return x.textContent; }); o.safe = q('.tk-faway b') === null; send(); o.first = [xhrs.length, q('.tk-dline').textContent, TA.value];
      tick(1000); var x = send(); o.second = [parts(x).text, xhrs.length, q('.tk-dline').textContent]; tick(100); type('다음'); var K0 = function(){ return posts().filter(function(c){ return /sessionchat$/.test(c.url); }).length; }; await R.scApi.keepCompose(); o.kept = K0(); tick(1000); R.scApi.keepCompose(); o.kept2 = K0(); return o;""")
    assert r["chips"] == ["smartphone폰에만 있다<b>.mp4 84.0MB", "폰에서 올리는 중"] and r["safe"]
    assert r["first"] == [0, "폰에서 올리는 중인 첨부가 있다. 한 번 더 누르면 빼고 보낸다", "글"] and r["second"] == ["글", 1, ""]
    assert r["kept2"] - r["kept"] == 1


TEMP = "ON.attr += ' data-role=\"temp\" data-sec=\"20\"';"


def test_closed_helper_moves_the_draft_on_the_server_once():
    r = _chat(_FILES + TEMP + """var o = {}; await start({t: '글', f: [{id: D1, name: 'a'}]}); pick(['a.png']); await flush(); var x = send(); await x.respond(409, {error: '닫혔다', closed: true}); await release(); await release();
      tick(200); await flush(); var m = last(moves()); o.move = [body(m).to, body(m).rev, body(m).text, moves().length, chips(), pendLn()]; o.file = [db['20'].map(function(f){ return f.name; }), Object.keys(db).length];
      await reply(m, 200, JSON.stringify({ok: true, rev: 9, k: K2})); await flush(); o.after = [TA.value, 'talk:draft:20' in ss]; await reply(last(drafts()), 200, state({rev: 9, k: K2})); o.end = [chips(), saved()]; return o;""")
    assert r["move"] == ["20", "5", "글", 1, ["#d0123456789abcdef"], None] and r["file"] == [["a.png"], 1]
    assert r["after"] == ["", False] and r["end"] == [[], None]


@pytest.mark.parametrize("answer,want", [
    ("{ok: true, none: true}", ["", None, False]),
    ("{ok: true, held: 'rules', kept: true, rev: 5}", ["글", None, "쓰던 글은 이 대화에 있다"]),
    ("{ok: true, held: 'secret', rev: 9}", ["", "글", False]),
    ("{ok: true, rev: 9, left: ['a']}", ["", None, "1장"]),
])
def test_closed_helper_honours_what_the_server_kept(answer, want):
    r = _chat(_FILES + TEMP + """ON.form = '<p class="tk-ckeep" data-t="{n}장" hidden></p>'; await start({t: '글'}); await send().respond(409, {closed: true}); await release(); await release(); tick(200); await flush();
      await reply(last(moves()), 200, JSON.stringify(""" + answer + """)); await flush(); var k = q('.tk-ckeep'), t = ss['talk:draft:20']; return [TA.value, t ? JSON.parse(t).t : null, k.hidden ? false : k.textContent];""")
    assert r == want


def test_closed_helper_falls_back_when_the_server_is_out_of_reach():
    """세 번 못 닿으면 이 기기로 옮긴다. 원본이 있는 첨부는 파일로 가고, 없는 것은 이 대화에 남는다."""
    r = _chat(_FILES + TEMP + """var o = {}; await start({t: '글', f: [{id: D2, name: 'far'}]}); pick(['a.png']); await flush(); await up(last(ups()), D1); await release(); tick(800); await flush(); await wrote();
      await send().respond(409, {closed: true}); for (var i = 0; i < 3; i++) { await release(); tick(200); await flush(); await reply(last(moves()), 502, ''); tick(5000); await flush(); }
      await release(); await release(); o.n = moves().length; o.text = JSON.parse(ss['talk:draft:20']).t; o.file = (db['20'] || []).map(function(f){ return f.name; }); o.here = [TA.value, chips(), saved().f.length]; return o;""")
    assert r == {"n": 3, "text": "글", "file": ["a.png"], "here": ["", ["#d1123456789abcdef"], 1]}


def test_bubble_moved_to_another_talk_leaves_the_composer_alone():
    """못 간 말풍선을 옮기는 것은 글 칸의 보내기가 아니다 — 그 누름의 표를 싣고, 쓰던 글은 계속 이어진다."""
    r = _chat(_FILES + """var o = {}; await start({t: '글'}); var p = parts(send()); await last(xhrs).respond(400, {error: '안 된다'}); type('다음 글'); var s = R.scApi.pend('1', 'peek');
      tap(pb()); tap(pendLn().querySelector('[data-sa=move]'), 300, 180); await flush(); var g = last(calls); await reply(g, 200, JSON.stringify({rows: [{iid: 8, name: '저쪽', k: '#8'}], ok: true})); tick(700); await flush();
      return [s.n, !!s.dr, p.pn];""")
    assert r == [1, True, "1"]


# 창의 잠금(`navigator.locks`)과 다른 창 — `live` 는 다른 창이 쥔 열쇠, `mine()` 은 이 이슈의 파일 칸들
_OWNER = r"""
      var L1 = '7:11111111111111111111', L2 = '7:22222222222222222222', live = {}, lk = {}, waits = [];
      window.AbortController = AbortController;
      window.navigator = {locks: {request: function(name, o, f){ return new Promise(function(res, rej){
        function go(){
          if (lk[name] || Object.keys(live).some(function(k){ return name.slice(-k.length - 1) === ':' + k; })) return false;
          lk[name] = true; Promise.resolve(f({})).then(function(){ delete lk[name]; waits = waits.filter(function(w){ return !w(); }); res(); }); return true;
        }
        if (go()) return;
        waits.push(go); o.signal.addEventListener('abort', function(){ waits = waits.filter(function(w){ return w !== go; }); rej(new Error('abort')); });
      }); }}};
      function mine(){ return Object.keys(db).filter(function(k){ return /^7(:|$)/.test(k); }); }
      function rec(names, o){ return Object.assign({at: clock.t, f: names.map(function(n){ return {name: n, type: 'image/png', size: 1000}; }), up: []}, o); }
      function names(k){ return db[k].f.map(function(f){ return f.name; }); }
      async function settled(){ await release(); tick(1100); await release(); }
"""


def test_another_window_cannot_take_away_a_file_going_up():
    """다른 창이 제 것을 보내거나 비워도, 이 창이 올리던 파일은 다 올라가 글 칸에 선다."""
    r = _chat(_FILES + _OWNER + """var o = {}; await start({t: '글'}); db[L1] = rec(['b.png']); live[L1] = 1; pick(['a.png']); await release(); o.keys = mine().length;
      delete db[L1]; delete db['7']; await up(last(ups()), D1); await release(); o.chips = chips(); o.up = mine().map(function(k){ return db[k].up.map(function(x){ return x.id; }); }); return o;""")
    assert r == {"keys": 2, "chips": ["#d0123456789abcdef"], "up": [["d0123456789abcdef"]]}


def test_files_of_a_dead_window_come_back_in_one_window_and_a_live_ones_stay():
    r = _chat(_FILES + _OWNER + """var o = {}; ON.attr = ' data-sync="1" data-sync-mb="0"'; db[L1] = rec(['live.png']); live[L1] = 1; db[L2] = rec(['dead.png']); db['7'] = rec(['old.png']).f; db['70:' + L1.slice(2)] = rec(['x']);
      await open([], ON); await settled(); o.chips = chips(); o.live = names(L1); o.keys = mine().length; o.own = names(mine().filter(function(k){ return k !== L1; })[0]); o.other = Object.keys(db).length;
      live = {}; delete db[L1]; await open([], ON); await settled(); o.again = [chips(), mine().length]; return o;""")
    assert sorted(r["chips"]) == ["dead.png", "old.png"] and r["live"] == ["live.png"] and r["keys"] == 2 and sorted(r["own"]) == ["dead.png", "old.png"] and r["other"] == 3
    assert sorted(r["again"][0]) == ["dead.png", "old.png"] and r["again"][1] == 1


def test_window_that_took_over_files_clears_the_dead_windows_news_and_names_a_live_one():
    """다시 연 창이 제 파일을 「다른 창에만 있다」로 보지 않는다 — 이어받은 칸의 이름을 쓰기의 `over` 에 싣는다. 산 창의 소식은 「다른 창」으로 선다."""
    r = _chat(_FILES + _OWNER + """var o = {}, D = 'abcdefabcdefabcdefab', big = function(n){ return {kind: 'desk', ago: 1, l: [{name: n, size: 9, why: 'big'}]}; }; ss['talk:dev'] = D; ON.attr = ' data-sync="1" data-sync-mb="0"';
      db[L1] = rec(['live.png']); live[L1] = 1; db[L2] = rec(['dead.png']); var up = {}; up[D + '-111111111111'] = big('live.png'); up[D + '-222222222222'] = big('dead.png');
      await open([], ON); await settled(); await flush(); await reply(last(drafts()), 200, state({up: up})); await release();
      var away = [].slice.call(R.querySelectorAll('.tk-faway')).map(function(x){ return x.textContent; }); o.away = away; tick(1500); await flush();
      var x = d(last(drafts(true))); o.over = x.over; o.me = x.dev.indexOf(D + '-') === 0 && x.dev.length === 33 && x.dev !== D + '-222222222222'; o.up = x.up.map(function(y){ return y.name; }); return o;""")
    assert len(r["away"]) == 1 and "다른 창에만 있다" in r["away"][0] and "live.png" in r["away"][0]
    assert r["over"] == ["abcdefabcdefabcdefab-222222222222"] and r["me"] and r["up"] == ["dead.png"]


def test_without_locks_a_mark_in_the_store_tells_a_live_window():
    """https 가 아닌 주소에는 잠금이 없다. 산 창은 저장소에 때를 적어 두고(20초마다), 새 창은 그 때가 90초 안이면 그 창의 파일을 안 가져온다 — 가져오면 두 번 올라가고
    두 번 나간다. 새로 읽거나 닫는 창은 표를 걷어 곧바로 이어받게 한다."""
    r = _chat(_FILES + _OWNER + """var o = {}, W1 = 'talk:win:' + L1, leave = []; window.navigator = {}; window.setInterval = fakeSetInterval; window.addEventListener = function(t, f){ if (t === 'pagehide') leave.push(f); }; ON.attr = ' data-sync="1" data-sync-mb="0"';
      db[L1] = rec(['live.png']); ss[W1] = String(clock.t); db[L2] = rec(['dead.png']); ss['talk:win:' + L2] = String(clock.t - 91000);
      await open([], ON); await settled(); o.chips = chips(); o.live = !!db[L1];
      function mark(){ var k = mine().filter(function(k){ return k !== L1 && k !== L2; })[0]; return k && ss['talk:win:' + k]; }
      var was = +mark(); tick(20000); o.beat = +mark() > was; o.old = ('talk:win:' + L2) in ss; leave.forEach(function(f){ f(); }); o.left = mark() === undefined;
      ss[W1] = String(clock.t - 91000); await open([], ON); await settled(); o.again = chips(); return o;""")
    assert [r["chips"], r["live"], r["beat"], r["old"], r["left"]] == [["dead.png"], True, True, False, True]
    assert sorted(r["again"]) == ["dead.png", "live.png"]


def test_taken_files_are_not_dropped_before_they_are_written_again():
    """이어받은 창이 곧바로 닫혀도 파일이 남는다. 고치기가 글 칸을 먼저 채웠으면 손대지 않고 둔다."""
    r = _chat(_FILES + _OWNER + """var o = {}; ON.attr = ' data-sync="1" data-sync-mb="0"'; db[L2] = rec(['dead.png']); o.min = 9; var del = 0;
      await open([], Object.assign({hold: true}, ON)); while (held.length) { held.shift()(); await flush(); o.min = Math.min(o.min, mine().length); } o.now = chips();
      db = {}; db[L2] = rec(['dead.png']); await open([], Object.assign({hold: true}, ON)); R.scApi.fill('고칠 글', []); await settled(); o.fill = [chips(), names(L2)]; return o;""")
    assert r["min"] == 1 and r["now"] == ["dead.png"] and r["fill"] == [[], ["dead.png"]]


def test_uploaded_number_that_never_reached_the_draft_is_not_lost_with_its_window():
    """다른 창이 저장소 칸을 덮어 번호가 거기 없어도, 죽은 창의 파일 칸이 번호와 원본을 함께 든다. 글 칸에서 뺀 것은 다시 안 선다."""
    r = _chat(_FILES + _OWNER + """var o = {}; var x = rec([], {up: [{id: D1, f: rec(['a.png']).f[0]}]}); db[L2] = x; ss['talk:draft:7'] = JSON.stringify({t: '딴 글', at: Date.now()});
      await open([], ON); await settled(); o.a = chips(); await reply(drafts()[0], 200, state({rev: 5})); tick(1000); await flush(); o.w = d(last(writes())).f.map(function(y){ return y.id; });
      ss = {'talk:draft:7': JSON.stringify({t: '글', at: Date.now(), g: JSON.stringify(['글', '', [D1]]), r: 5, k: K, e: 1})}; db = {}; db[L2] = x; await open([], ON); await settled(); o.b = chips(); return o;""")
    assert r == {"a": ["#d0123456789abcdef"], "w": ["d0123456789abcdef"], "b": []}


def test_window_overwriting_the_store_keeps_the_others_attachment_numbers():
    r = _windows("""await start({t: '글'}); await other(function(s){ s.f = [{id: 'd0123456789abcdef', name: 'a'}, {id: 5, name: 'b'}]; }); o.a = chips(); type('글 더'); o.b = [chips(), saved().f.length, saved().t];""")
    assert r == {"a": [], "b": [["#d0123456789abcdef", "#5"], 2, "글 더"]}


def test_old_file_records_expire_and_are_capped():
    r = _chat(_FILES + _OWNER + """var o = {}, now = clock.t, DAY = 86400000; for (var i = 0; i < 45; i++) db[(100 + i) + ':' + L1.slice(2)] = rec(['x'], {at: now - i * 1000});
      db['99:' + L1.slice(2)] = rec(['x'], {at: now - 15 * DAY}); db['98'] = rec(['x']).f; db['share:file'] = {}; db[L1] = rec(['old.png'], {at: now - 15 * DAY}); await open([], ON); await settled(); var k = Object.keys(db);
      o.n = k.filter(function(x){ return /^1\\d\\d:/.test(x); }).length; o.first = '100:' + L1.slice(2) in db; o.gone = ['99:' + L1.slice(2) in db, L1 in db]; o.kept = ['98' in db, 'share:file' in db, chips()]; return o;""")
    assert r == {"n": 40, "first": True, "gone": [False, False], "kept": [True, True, []]}


def test_replaced_pane_hands_its_files_over_and_its_late_answer_does_nothing():
    """같은 문서에서 대화 면이 새로 묶였다 — 떨어진 면은 올리던 것을 끊고 놓으며, 늦게 온 답으로 아무것도 안 한다."""
    r = _chat(_FILES + _OWNER + """var o = {}; await start({t: '글'}); pick(['a.png']); await release(); var u0 = last(ups()); await start({t: '글'}); await release(); o.a = [u0.o.signal.aborted, chips(), ups().length];
      await up(last(ups()), D2); await release(); await up(u0, D1); await release(); o.b = [chips(), saved().f.map(function(x){ return x.id; }), mine().length]; return o;""")
    assert r == {"a": [True, ["a.png"], 1], "b": [["#d1123456789abcdef"], ["d1123456789abcdef"], 1]}


def test_file_attached_after_a_lost_answer_is_not_the_old_messages():
    """답을 잃은 글 곁에 새로 붙인 사진은 그 글의 것이 아니다 — 새 글로 보내고, 그 글이 갔다고 들어도 사진은 남는다."""
    r = _chat(_FILES + """var o = {}; await start({t: '글'}); var x = send(), p = parts(x); x.out(); await open([], ON); await flush(); await reply(last(posts()), 0, ''); await flush(); await release(); await reply(last(drafts()), 200, state({t: '글'}));
      pick(['a.png']); await release(); await up(last(ups()), D1); await release(); await open([], ON); await flush(); var c = last(posts()), z = {}; c.o.body.parts.forEach(function(y){ z[y[0]] = y[1]; }); o.ask = [z.once === p.once, 'fids' in z];
      await reply(c, 200, JSON.stringify({mid: 'm1', state: 'sent'})); await flush(); o.after = [TA.value, chips()];
      type('글 둘'); x = send(); p = parts(x); x.out(); await open([], ON); await flush(); await reply(last(posts()), 0, ''); await flush(); await release(); await reply(last(drafts()), 200, state({t: '글 둘', f: [{id: D1, name: 'a'}]}));
      pick(['b.png']); await release(); await up(last(ups()), D2); await release(); var w = parts(send()); o.send = [w.once === p.once, w.dn === p.dn, w.fids]; return o;""")
    assert r == {"ask": [True, False], "after": ["", ["#d0123456789abcdef"]], "send": [False, False, "d0123456789abcdef,d1123456789abcdef"]}


def test_message_that_carried_a_new_file_is_not_repeated_without_it():
    """가는 중인 새 파일은 되살리지 못한다. 새로 연 창이 같은 열쇠로 보내면 산 창의 보내기가 「이미 받았다」가 되어 파일이 사라진다 — 새 글로 보낸다."""
    r = _chat(_FILES + """var o = [], again = async function(){ await open([], ON); await flush(); await reply(last(posts()), 0, ''); await flush(); await release(); await reply(last(drafts()), 200, state({})); };
      ON.attr = ' data-sync="1" data-sync-mb="0"'; await start({t: '글'}); pick(['a.png']); var x = send(), p = parts(x); x.out(); await again(); o.push(TA.value); await again(); var w = parts(send()); o.push(w.text, w.once === p.once, w.dn === p.dn); return o;""")
    assert r == ["글", "글", False, False]


def test_attachment_the_console_lost_is_said_when_there_is_no_original():
    r = _chat(_FILES + """await start({t: '글', f: [{id: D1, name: 'a.png'}]}); type('글 더'); tick(800); await flush(); await wrote({gone: [D1]}); return [chips(), q('.sc-err').textContent];""")
    assert r == [[], "글 칸의 첨부가 관제소에 없다. 빼거나 다시 붙인 뒤 보낸다"]


def test_closed_helper_loses_no_attachment_when_syncing_stopped_midway():
    r = _chat(_FILES + TEMP + """ON.form = '<p class="tk-ckeep" data-t="{n}장" hidden></p>'; await start({t: '글', f: [{id: D2, name: 'far'}]}); pick(['a.png', 'b.png']); await release(); await up(ups()[0], D1); await release();
      await reply(ups()[1], 200, JSON.stringify({held: 'off'})); await send().respond(409, {closed: true}); await release(); tick(200); await release(); var k = q('.tk-ckeep');
      return [TA.value, chips(), k.hidden ? '' : k.textContent, db['20'].map(function(f){ return f.name; }).sort(), JSON.parse(ss['talk:draft:20']).t, saved().f.length];""")
    assert r == ["", ["#d1123456789abcdef"], "1장", ["a.png", "b.png"], "글", 1]


def test_preview_that_cannot_be_drawn_releases_its_address_and_falls_back_to_the_uploaded_copy():
    r = _chat(_FILES + """var n = 0; URL.revokeObjectURL = function(){ n++; }; await start({t: '글'}); pick(['a.png']); q('.tk-fc img').onerror(); await release(); await up(last(ups()), D1); var im = q('.tk-fk img'), was = im.src; im.onerror(); return [n, was.indexOf('/talk/draft/file/') < 0, im.src.indexOf('/talk/draft/file/' + D1 + '?small=1') >= 0];""")
    assert r == [2, True, True]                       # 올라간 뒤에는 관제소의 사본으로 물러선다


def test_off_never_uploads():
    r = _chat(_FILES + """ON.attr = ' data-sync="0" data-sync-mb="30"'; await open([], ON); type('글'); pick(['a.png']); await release(); tick(5000); await flush();
      return [ups().length, drafts().length, Object.keys(db).sort(), parts(send()).img, chips()];""")
    assert r == [0, 0, ["7"], "a.png", []]


def test_uploaded_chip_is_not_styled_as_the_focus_line_key():
    """집중 보기의 글쇠 표지가 같은 이름을 쓴다 — 폰에서 그 표지를 숨기는 규칙이 글 칸의 올라간 첨부까지 숨기지 않게."""
    css = (pathlib.Path(ui.__file__).parent / "web" / "talk.css").read_text(encoding="utf-8")
    rules = re.findall(r"[^{}]*\.tk-fk\{", css)
    assert rules and all(".tk-fln .tk-fk{" in r for r in rules)


def test_fake_server_answers_like_the_real_one(tmp_path):
    """이 파일의 가짜 서버(`_WORLD`)가 `talkdraft.py` 와 같은 답을 내는지 같은 차례를 먹여 견준다. 갈리면 걸음 시험의 초록은 뜻이 없다."""
    r = subprocess.run([sys.executable, "tests/draft_parity.py", "0", "120"], cwd=pathlib.Path(__file__).parent.parent, capture_output=True, text=True, timeout=120,
                       env={**os.environ, "WATCHDOG_TRACKER_DB": str(tmp_path / "t.db"), "WATCHDOG_HOME": str(tmp_path)})
    assert r.returncode == 0 and "갈린 판 0 " in r.stdout and re.search(r"계약 \{'본 수': [1-9]\d*, 'S1': 0, 'S2': 0, 'S3': 0, 'S4': 0, '5절 같은 글': 0, '7절 rev': 0\}", r.stdout), r.stdout + r.stderr
