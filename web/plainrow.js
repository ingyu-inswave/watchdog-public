/* 대화 목록(`/talk`, 이슈 #20544)의 행 — 메뉴, 밀기, 키. 목록 화면만 싣는다(`plainpage.render_page`, `web/plainchat.js` 뒤).
   - 메뉴: 마우스 오른쪽 누름, 키 `.`, 폰은 길게 누르기(500ms, web/swipe.js `detail` 의 `lift`). 몸은 `<template id="pc-rowmenu">` 이고 뜬 판과
     시트는 폴더 판과 같은 `wdPlain.lay` 다. 동작은 `wdPlainOps.run` — 그 표에 줄이 없는 동작(`promote`)은 메뉴에 세우지 않는다.
   - 번호 없는 행(`a[data-sid]`, 관제소 밖에서 연 세션)의 메뉴는 「대화로 열기」 하나다(번호가 있어야 하는 동작은 모두 뺀다). 밀기는 없고, `j`·`k` 는 초점만 옮긴다.
   - 밀기: 왼쪽 = 보관 하나(공용 엔진 web/swipe.js, 문턱도 그대로). 서버가 보관할 수 있다고 한 행(`data-can-archive`)만 밀린다.
   - 키: 글쇠 층(web/keys.js)이 `wdPlainRow` 를 부른다. 글 칸·뜬 판 거르기는 그쪽이 먼저 한다. */
(function () {
  'use strict';
  var W = window, D = document, pc = D.getElementById && D.getElementById('pc'), P = W.wdPlain, O = W.wdPlainOps, S = W.esqSwipe;
  /* 다음 자리 — `at` 은 지금 자리(없으면 -1), `first` 는 자리가 없을 때 설 행. 끝에서는 그대로다 */
  function next(n, at, d, first) { return !n ? -1 : at < 0 ? Math.max(0, first) : Math.max(0, Math.min(n - 1, at + d)); }
  /* 메뉴에서 뺄 동작 — `r` 은 행의 {pinned, archived, issue, place(폴더를 바꿀 수 있나)}, `ops` 는 있는 동작 이름 */
  var OWN = ['pin', 'unpin', 'rename', 'promote', 'place', 'archive', 'unarchive', 'delete'];      /* 번호가 있어야 하는 동작 */
  function drops(r, ops) {
    if (r.sid) return OWN;                                                /* 번호 없는 행은 「대화로 열기」만 남는다 */
    return [r.pinned ? 'pin' : 'unpin', r.archived ? 'archive' : 'unarchive'].concat(r.place ? [] : ['place'], r.issue || ops.indexOf('promote') < 0 ? ['promote'] : [],
      r.archived && !r.issue && ops.indexOf('delete') >= 0 ? [] : ['delete']);      /* 지우기는 보관한 대화에만, 이슈가 된 것은 이슈 화면에서 */
  }
  /* 보관이 쉬는 까닭(서버 `plainlist.Row.arch_note`) — 쉬지 않으면 빈 글 */
  function why(r) { return r.can || r.archived ? '' : r.why || '답을 마친 뒤에'; }
  /* 되돌리기 줄 — 알림 줄(`body>.nx-toast`, 늦게 뜬 것이 위)의 맨 끝 하나만 본다. 걷히는 중(`gone`)이거나 되돌릴 단추가 없으면 -1 */
  function undoAt(ts) { var i = ts.length - 1; return i >= 0 && !ts[i].gone && ts[i].undo ? i : -1; }
  /* `r` — 열린 대화의 글 칸으로. 칸이 아직 안 실렸거나 바뀌는 중이면 실리는 대로 이어 간다('wait') */
  function writeStep(hasField, pending, ready) { return hasField && !pending && ready ? 'focus' : 'wait'; }
  var PURE = { next: next, drops: drops, why: why, undoAt: undoAt, writeStep: writeStep };
  W.wdPlainRow = { _p: PURE };
  if (!pc || !P || !O || !O.list) return;

  var box = pc.querySelector('[data-pc-rows]'), tpl = D.getElementById('pc-rowmenu'), L = O.list, open = null;
  function rows() { return Array.prototype.slice.call(box.querySelectorAll('.pc-row')); }
  function idOf(r) { return +r.getAttribute('data-id'); }
  function byId(id) { return box.querySelector('.pc-row[data-id="' + id + '"]'); }
  function shown() { return box.getClientRects().length > 0; }            /* 한 칸에서 대화를 열면 목록이 안 보인다 */
  function held() { var a = D.activeElement; return a && a.classList.contains('pc-row') && box.contains(a) ? a : null; }
  function facts(r) {
    var h = function (k) { return r.hasAttribute('data-' + k); };
    return { sid: h('sid'), pinned: h('pinned'), archived: h('archived'), issue: h('issue'), can: h('can-archive'), why: r.getAttribute('data-why') || '', place: h('can-place'), state: r.getAttribute('data-state') };
  }
  function ctx(r) { return L.ctx(idOf(r), r.title); }

  /* ── 동작 ── */
  function act(op, r) {
    if (op === 'adopt') return P.adopt(r);
    var c = ctx(r), id = c.id;
    if (op === 'archive') return O.run(op, c, null, true).then(function (ok) { if (ok) L.archived(id, c.title); });
    if (op === 'place') return pick(r, c);
    if (op === 'rename') {
      c.host = r.parentNode;
      c.buttons = W.matchMedia('(pointer:coarse)').matches;
      c.closed = function (had) {
        P.hold(-1);
        var now = byId(id);
        if (had && now) now.focus({ preventScroll: true });
      };
      if (!c.host.querySelector('form.po-rn')) P.hold(1);
    }
    c.anchor = r;                                                          /* 판을 여는 동작(이슈로 바꾸기)이 설 자리 */
    return O.run(op, c);
  }

  /* 폴더 바꾸기 — 새 대화 칸의 폴더 판과 같은 줄이다. 고르면 바로 다시 간다(기다리는 대화는 폴더만 바뀐다) */
  function pick(r, c) {
    var d = D.createElement('div'), b = r.getBoundingClientRect(), m, n;
    d.className = 'pc-pan';
    d.appendChild(D.importNode(D.getElementById('pc-place').content, true));
    m = d.querySelector('[data-pc-model]'); if (m) m.remove();
    n = d.querySelector('.pc-sh .c-mut'); if (n) n.textContent = c.title;
    Array.prototype.forEach.call(d.querySelectorAll('[data-repo]'), function (x) { x.setAttribute('aria-checked', 'false'); });      /* 표시는 새 대화 칸의 것이다 */
    P.lay(d, { label: '폴더 바꾸기', from: r, kind: 'row-place', at: { x: b.left + 40, y: b.bottom + 4 }, act: function (x) {
      var k = x.getAttribute('data-repo');
      if (!k) return;
      P.shut(true);
      O.run('place', c, { repo: k });
    } });
    return Promise.resolve(true);
  }

  /* ── 메뉴 ── */
  function menu(r, at, pid) {
    var f = facts(r), no = why(f), d = D.createElement('div'), words, name = r.getAttribute('data-place');
    function q(s) { return d.querySelector(s); }
    P.shut();
    d.className = 'pc-pan pc-rm';
    d.appendChild(D.importNode(tpl.content, true));
    drops(f, Object.keys(O.OPS)).concat(f.sid ? [] : ['adopt']).forEach(function (op) { var b = q('[data-pc-op=' + op + ']'); if (b) b.remove(); });
    words = Array.prototype.map.call(r.querySelectorAll('.pc-s>b'), function (b) { return b.textContent; });
    if (f.sid) { if (r.getAttribute('data-out')) words.push(r.getAttribute('data-out')); }
    else if (!words.length || (f.state === 'new' && !f.archived)) words = ['답을 마침'];      /* 「새 답」은 목록이 말한다 — 여기는 지금 상태다 */
    if (name) words.push(name);
    q('[data-pc-rt]').textContent = r.title;
    q('[data-pc-rs]').textContent = words.join(' · ');
    var a = q('[data-pc-win]'), b = q('[data-pc-op=archive]');
    if (f.sid) {                                                          /* 번호도 새 창도 아직 없다 */
      [a, q('[data-pc-num]')].concat(Array.prototype.slice.call(d.querySelectorAll('hr'))).forEach(function (x) { if (x) x.remove(); });
      a = null;
    } else {
      q('[data-pc-rn]').textContent = idOf(r);
      a.href = a.getAttribute('href').replace('/0?', '/' + idOf(r) + '?');
      a.target = 'wd-talk-' + idOf(r);
    }
    if (b && no) { b.disabled = true; b.querySelector('[data-pc-why]').textContent = no; }
    var ok = P.lay(d, { label: r.title, from: r, kind: 'row', at: at, hold: pid, act: function (b, e) {
      if (b.hasAttribute('data-pc-win')) { pop(b, e); P.shut(true); return; }
      var op = b.getAttribute('data-pc-op');
      P.shut(true);
      if (op) act(op, r);
    }, closed: function () { open = null; r.classList.remove('mo'); P.hold(-1); } });
    if (!ok) return false;
    open = r;
    r.classList.add('mo');
    P.hold(1);
    return true;
  }
  /* 길게 눌렀는데 메뉴가 안 열리면(다른 시트가 이미 떠 있다 등) 손을 뗄 때의 click 이 행 링크로 떨어져 대화가 열린다 — 그 click 하나를 삼킨다 */
  function eatClick() {
    function h(e) { e.preventDefault(); e.stopPropagation(); done(); }
    function done() { clearTimeout(t); box.removeEventListener('click', h, true); }
    var t = setTimeout(done, 450);
    box.addEventListener('click', h, true);
  }
  /* 새 창 — 대화 머리의 「새 창으로 열기」와 같은 창 이름과 크기(web/popout.js). 못 띄우면 링크 그대로 간다 */
  function pop(a, e) {
    if (e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    var r = null;
    try { r = W.wdPopout ? W.wdPopout.open(a.href, a.target, 'narrow') : null; } catch (x) {}
    if (r) e.preventDefault();
  }
  /* 마우스를 올린 행 끝의 단추(이슈 #20618) — 메뉴의 그 줄을 누른 것과 같다. 초점을 행에 두어 행이 빠진 뒤 그 자리의 다음 행이 받게 한다 */
  box.addEventListener('click', function (e) {
    var b = e.target.closest ? e.target.closest('.pc-qa') : null, r = b && b.parentNode.querySelector('.pc-row');
    if (!r) return;
    r.focus({ preventScroll: true });
    act(b.getAttribute('data-pc-quick'), r);
  });
  box.addEventListener('contextmenu', function (e) {
    var r = e.target.closest ? e.target.closest('.pc-row') : null;
    if (!r || e.shiftKey || (S && S.phone())) return;                      /* 폰은 길게 누르기가 연다. Shift 는 브라우저 메뉴로 남긴다 */
    e.preventDefault();
    menu(r, { x: e.clientX, y: e.clientY });
  });

  /* ── 폰 — 길게 누르기와 밀기 ── */
  if (S) {
    S.detail('#pc', '.pc-row', { tap: 'hold', lift: function (r, pid) {
      if (menu(r, null, pid)) S.buzz(); else eatClick();
      return true;                                                       /* 손가락은 이미 우리 몫 — 엔진이 빈 시트를 열지 않게 */
    } });
    S.bind('#pc', '.pc-row', function (r, dir) {
      if (dir !== 'l' || !r.hasAttribute('data-can-archive')) return null;
      return { label: '보관', icon: 'inventory_2', cls: 'put', run: function (row) {
        var c = ctx(row), t = Date.now(), back = S.fold(row);
        P.hold(1);
        O.run('archive', c, null, true).then(function (ok) {
          if (!ok) { back(); P.hold(-1); return; }
          setTimeout(function () { P.hold(-1); L.archived(c.id, c.title); }, Math.max(0, S.dur() - (Date.now() - t)));      /* 접히는 움직임이 끝난 뒤 갈아 끼운다 */
        });
      } };
    });
  }

  /* ── 키 ── */
  function go(d) {
    var rs = rows(), me = held(), sel = P.sel(), at = me ? rs.indexOf(me) : rs.indexOf(byId(sel)), top = box.getBoundingClientRect().top;
    var first = rs.findIndex(function (r) { return r.getBoundingClientRect().bottom > top; }), r = rs[next(rs.length, at, d, first)];
    if (!r) return;
    if (shown()) { r.focus({ preventScroll: true }); r.scrollIntoView({ block: 'nearest' }); }
    if (sel && !r.hasAttribute('data-sid')) P.to(idOf(r));                 /* 대화가 열려 있으면 오른쪽이 따라온다 — 번호 없는 행은 초점만(번호를 만들지 않는다) */
  }
  /* 이슈가 된 대화의 칸은 보통 이슈의 대화 면이라 글쇠를 안 보낸다 — 그 문서의 키 층이 부를 길을 여기서 달아 준다(web/keys.js 가 `wdPlainOps` 의
     `framed`·`send` 만 본다) */
  var frame = pc.querySelector('#pc-frame');
  function wire() {
    var w = frame.contentWindow, o;
    try {
      if (!w._kb0 || (w.wdPlainOps && w.wdPlainOps.framed)) return;
      o = w.wdPlainOps = w.wdPlainOps || {};
    } catch (e) { return; }                                               /* 딴 출처의 문서 */
    o.framed = true;
    o.send = L.key;
    L.escKey(w, L.key);
  }
  frame.addEventListener('load', wire);
  wire();

  function inList() { var a = D.activeElement; return !a || a === D.body || a === D.documentElement || box.contains(a); }
  var K = W.wdPlainRow;
  K.step = function (d) { if (d) go(d); };
  /* ↑·↓ — 초점이 목록이나 본문일 때만. 거르기 칸의 ↓ 는 키 바탕(web/kbdbase.js)이 받는다 */
  K.arrow = function (d) { if (!shown() || !inList() || !rows().length) return false; go(d); return true; };      /* 목록이 가려진 한 칸이면 본문을 굴리게 둔다 */
  K.menu = function () {
    var r = held() || byId(P.sel()), b;
    if (!r || !shown()) return;
    b = r.getBoundingClientRect();
    r.scrollIntoView({ block: 'nearest' });
    b = r.getBoundingClientRect();
    menu(r, { x: b.left + 40, y: b.bottom + 4 });
  };
  K.pin = function () {
    var r = held() || byId(P.sel());
    if (r && !r.hasAttribute('data-sid')) act(r.hasAttribute('data-pinned') ? 'unpin' : 'pin', r);
    return !!r;
  };
  /* `z`·Esc — 열린 대화의 집중 보기(web/talkfocus.js). 글쇠가 목록에 있어도 대화가 받는다 */
  K.focus = function () { try { return P.sel() && frame.contentWindow.wdTalkFocus || null; } catch (e) { return null; } };
  /* 열린 대화가 집중 보기를 들고 날 때 부른다 — 이 문서 맨 위 탭 줄도 함께 걷는다(`html.zen`, 레일은 그대로). 목록에서 먼저 켠 `z` 는 그 키가 푼다 */
  var ownZen = false;
  K.focused = function (on) {
    var h = D.documentElement;
    if (on === ownZen || (on && h.classList.contains('zen'))) return;
    ownZen = on;
    h.classList.toggle('zen', on);
  };
  /* `r` — 열린 대화의 글 칸. 새 대화 칸이면 거짓(키 층이 이 문서의 글 칸으로 간다) */
  var wantWrite = 0;                                                       /* 칸이 안 실렸을 때 `r` 을 받은 때 — 실리면 그 글 칸으로 이어 간다 */
  function field() {
    try { return frame.contentDocument.querySelector('textarea[data-wd-compose]:not(:disabled)'); } catch (e) { return null; }
  }
  function writeIn() { var t = field(); if (!t) return false; frame.contentWindow.focus(); t.focus(); return true; }
  K.write = function () {
    var ready = false;
    if (!P.sel()) return false;
    try { ready = frame.contentDocument.readyState === 'complete'; } catch (e) {}
    if (writeStep(!!field(), P.pending(), ready) === 'focus') writeIn(); else wantWrite = Date.now() + 3000;
    return true;
  };
  frame.addEventListener('load', function () { if (wantWrite > Date.now() && !P.pending()) { wantWrite = 0; writeIn(); } });
  /* Ctrl+Z — 되돌리기 줄(보관·이름·고정 등 10초)이 떠 있는 동안만 그 단추를 누른 것과 같다. 글 칸의 Ctrl+Z 는 그 칸 몫이고 z 홑 키(집중 보기)는 건드리지
     않는다(저장소 고르기 `web/repopanel.js` 와 같은 약속) */
  function undoButton() {
    var ts = Array.prototype.slice.call(D.querySelectorAll('body>.nx-toast')), i = undoAt(ts.map(function (t) { return { gone: t.style.pointerEvents === 'none', undo: !!t.querySelector('button:not(.now)') }; }));
    return i < 0 ? null : ts[i].querySelector('button:not(.now)');
  }
  /* 칸 문서에 떠 있는 되돌리기 줄 — 칸 안에서 바꾼 것의 줄은 칸 문서에 선다(`web/plainops.js` `API.undo`). 눌렀으면 참 */
  function paneUndo() {
    try { return !!frame.contentWindow.wdPlainOps.undo(); } catch (e) { return false; }
  }
  K.undo = function () { var b = undoButton(); if (b) b.click(); else paneUndo(); };      /* 대화 칸에서 온 것 — `wd-plain` 의 'undo' */
  W.addEventListener('keydown', function (e) {
    if (e.defaultPrevented || e.isComposing || !(e.ctrlKey || e.metaKey) || e.altKey || e.shiftKey) return;
    var k = W._kb0 && W._kb0.ch ? W._kb0.ch(e) : String(e.key || '').toLowerCase(), t = e.target, b;
    if (k !== 'z' || (t && t.closest && t.closest('textarea,select,[contenteditable],input:not([type=radio]):not([type=checkbox]):not([type=button]):not([type=submit])'))) return;
    b = undoButton();
    if (b) { e.preventDefault(); e.stopPropagation(); b.click(); }
    else if (paneUndo()) { e.preventDefault(); e.stopPropagation(); }
  });
  /* ← — 새 대화 칸의 단추나 본문에서 목록으로 */
  K.left = function () {
    if (held() || !shown() || !rows().length) return false;
    L.key('back');
    return true;
  };
})();
