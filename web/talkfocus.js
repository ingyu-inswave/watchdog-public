/* 대화 집중 보기(이슈 #20741, 시안 `specs/2026-12-26-talk-focus-20741-mockups/decisions.md`) — 머리, 면 줄, 바닥 칸을 걷어 본문만 남기고 맨 아래 한 줄
   (`.tk-fbar`)이 상태, 부름, 글 쓰기, 나가기를 진다. 기억하지 않는다 — 새로 열면 보통 화면이다.
   켜진 동안 문서 뿌리에 `focus-on` 이 붙는다: 꼴은 web/talk.css, 껍데기의 줄 걷기는 web/stage.js `hereSync`, 옆으로 밀기 쉬기는 web/swipe.js 가 읽는다.
   상태의 글은 `WDBusy.judge` 판정을 옮길 뿐 여기서 새로 판정하지 않는다. 결정 카드는 켜진 동안 저절로 펴지지 않고(web/deccard.js `root.dcApi`),
   나갈 때 그사이 온 결정을 오늘의 규칙으로 다시 본다. 부르는 자리는 `[data-fo=in|out|write|line]` 과 `window.wdTalkFocus`(web/keys.js 의 z·r). */
(function(){
  'use strict';
  function known(v){ return v !== null && v !== undefined; }
  function two(n){ return (n < 10 ? '0' : '') + n; }
  function hm(ms){ var d = new Date(ms); return two(d.getHours()) + ':' + two(d.getMinutes()); }
  /* 아래 줄의 글 — o 판정, s 신호와 도는 작업(`bgs`), t 서버 시계, dec 열린 결정 {n, title}. 나를 기다리는 것이 먼저고, 그 가운데 질문 카드와 권한
     요청이 결정보다 먼저다(카드 자리의 차례와 같다). act: dec·ask(나가며 그 카드로)·see(나가기만)·reload·bg·''(누를 일이 없다) */
  function say(o, s, t, dec, sec){
    var cut = o.lost ? '끊김 · ' : '';      /* 답을 기다리는 줄이 서 있어도 새 글이 안 오는 것은 말한다 — 다시 받기는 나가면 있다 */
    var r = {cls: '', sym: '', s: [o.w, o.wt].filter(Boolean).join(' '), d: o.rest || '', tm: '', go: '', act: ''};
    if (o.kind === 'card' || o.kind === 'perm') return {cls: 'call', sym: 'ask', s: cut + (o.kind === 'card' ? '질문' : '권한 요청'), d: '세션이 답을 기다린다', tm: '', go: '답하기', act: 'ask'};
    if (dec && dec.n) return {cls: 'call', sym: 'dec', s: cut + '결정', d: dec.title || '남은 결정 ' + dec.n + '건', tm: '', go: '답하기', act: 'dec'};
    if (o.lost) return {cls: 'lost', sym: '', s: r.s, d: '새 줄을 못 받았다', tm: '', go: '다시 받기', act: 'reload'};
    if (o.shape === 'me') { r.cls = 'call'; r.sym = 'ask'; r.go = '보기'; r.act = 'see'; return r; }
    if (o.bgw && s.bgs) {
      if (!o.quiet) r.s = '기다리는 중';
      r.d = s.bgs.first.name + (s.bgs.more ? ' ' + s.bgs.more : ''); r.act = 'bg';
      if (s.bgs.n === 1 && known(s.bgs.first.t0)) r.tm = sec(t - s.bgs.first.t0);
    } else if (o.work && (s.sub === 'stop' || s.sub === 'kill')) r.d = o.d || '';
    else if (o.work && o.tool) { r.d = o.tool.name; r.tm = sec(t - o.tool.t0); }
    else if (o.work) { r.d = o.tail || ''; if (!o.quiet && /^\d/.test(o.rest || '')) r.tm = o.rest; }
    else if (o.kind === 'idle' && !r.d && known(s.ended)) r.d = '턴 끝 ' + hm(s.ended);
    return r;
  }
  window.WDTalkFocus = {say: say};

  if (typeof document === 'undefined' || !document.getElementById) return;
  var root = document.getElementById('sessionchat'), api = root && root.scApi, H = document.documentElement;
  if (!root || !api || !root.classList || !root.classList.contains('talk') || window.wdTalkFocus) return;
  var bar = root.querySelector('.tk-fbar');
  if (!bar) return;
  var line = bar.querySelector('.tk-fln'), st = bar.querySelector('.tk-fst'), tell = bar.querySelector('.tk-fsay'), dot = st.querySelector('.mk');
  var hd = root.querySelector('.hd'), dock = root.querySelector('.sc-dockwrap'), body = api.body;
  var CALL = root.getAttribute('data-focus-line') === 'call', PEEK = 4000;
  /* 누를 것이 있는 자리 — 여기서의 누름은 「부를 때만」의 줄을 부르지 않는다 */
  var LIVE = 'a,button,summary,label,input,textarea,select,img,video,audio,[role=button],[data-act],.ln.tool,.tg,.seam.sfold';
  var on = false, eat = 0, act = '', called = '', peekT = 0, moved = [], runs = [], last = null, kept = null;
  function q(s){ return root.querySelector(s); }
  function K(){ return (window.esqFeel && window.esqFeel.K) || {dur: 300, again: 600}; }
  function calm(){ var F = window.esqFeel; return !Element.prototype.animate || !!(F && F.still && F.still()); }
  function phone(){ return !!(window.esqFeel && window.esqFeel.phone && window.esqFeel.phone()); }
  /* 글쇠가 흐름에 닿게 — 대화 목록의 칸이면 목록 문서가 쥐고 있던 초점부터 이 문서로 데려온다 */
  function flow(){ if (!document.hasFocus()) window.focus(); api.flow(); }
  function dc(){ return root.dcApi || null; }
  function put(el, v){ if (el && el.textContent !== v) el.textContent = v; }
  function shownEl(el){ return !!(el && !el.hidden && el.getClientRects().length); }

  /* ── 아래 줄 ── */
  function paint(o, s, t){
    last = [o, s, t];
    var d = dc() ? dc().left() : null, r = say(o, s, t, d, window.WDBusy.sec), key = r.cls === 'call' ? r.sym + (d ? d.did : '') + r.s : '';
    act = r.act;
    line.classList.toggle('call', r.cls === 'call'); line.classList.toggle('lost', r.cls === 'lost');
    [].forEach.call(st.querySelectorAll('[data-sym]'), function(x){ x.hidden = x.getAttribute('data-sym') !== r.sym; });
    dot.hidden = !!r.sym;
    put(st.querySelector('.s'), r.s); put(st.querySelector('.d'), r.d ? ' · ' + r.d : ''); put(st.querySelector('.tm'), r.tm);
    var go = st.querySelector('.go'), up = st.querySelector('.up');
    put(go, r.go); go.hidden = !r.go; up.hidden = act !== 'bg';
    if (act === 'bg') { if (!st.hasAttribute('data-bgo')) { st.setAttribute('data-bgo', ''); st.setAttribute('aria-haspopup', 'dialog'); st.setAttribute('aria-expanded', 'false'); } }
    else if (st.hasAttribute('data-bgo')) ['data-bgo', 'aria-haspopup', 'aria-expanded'].forEach(function(k){ st.removeAttribute(k); });
    if (act) st.removeAttribute('aria-disabled'); else st.setAttribute('aria-disabled', 'true');
    var w = bar.querySelector('.tk-fwr'), ta = api.write(), c = api.compose();
    w.hidden = !ta; w.querySelector('.dot').hidden = !(String(c.text).trim() || c.n);
    if (key && called !== null && key !== called) {       /* `called` null 은 막 들어온 때 — 이미 있던 부름은 알리지 않는다 */
      put(tell, r.s + ' — ' + r.d);
      if (window.esqFeel && window.esqFeel.buzz) window.esqFeel.buzz();
    }
    if (!key) put(tell, '');
    called = key;
  }
  function repaint(){ if (on && last) paint(last[0], last[1], last[2]); }
  function peek(){
    if (!CALL || !on) return;
    line.classList.add('peek');
    clearTimeout(peekT);
    peekT = setTimeout(function(){ line.classList.remove('peek'); }, PEEK);
  }

  /* ── 들고 나기 — 새 자리는 한 틱에 잡고, 걷히는 줄과 어쩔 수 없이 밀린 글만 움직인다 ── */
  /* 껍데기 안이면 칸의 위 끝도 함께 움직인다 — 화면에서의 높이로 잰다 */
  function top(){ try { var f = window.frameElement; return f ? f.getBoundingClientRect().top : 0; } catch (x) { return 0; } }
  function yOf(el){ return top() + el.getBoundingClientRect().top; }
  function anchor(end){
    var log = body.querySelector('.sc-log'), l = log ? log.children : [], b = body.getBoundingClientRect(), y = b.top + b.height / 2, i, r, x = null;
    for (i = end ? l.length - 1 : 0; i >= 0 && i < l.length; i += end ? -1 : 1) {
      r = l[i].getBoundingClientRect();
      if (!r.height) continue;
      x = l[i];
      if (end || r.bottom >= y) return x;
    }
    return x;
  }
  /* 새 줄 칩과 알림 줄은 걷히는 바닥 칸에서 아래 줄로 옮겼다 되돌린다 — 못 보낸 까닭과 되돌리기가 안 보이는 칸에 갇히지 않게 */
  function carry(){
    if (moved.length) { moved.forEach(function(m){ m[1].insertBefore(m[0], m[2]); }); moved = []; return; }
    ['.sc-newc', '.tk-noteslot', '.sc-noteslot'].forEach(function(s){
      var el = dock && dock.querySelector(s);
      if (!el) return;
      var stay = document.createComment('');
      el.parentNode.insertBefore(stay, el);
      moved.push([el, stay.parentNode, stay]);
      bar.insertBefore(el, line);
    });
  }
  function run(el, from, to, ease, done){
    var a = el.animate([{transform: 'translateY(' + from + 'px)'}, {transform: 'translateY(' + to + 'px)'}], {duration: K().dur, easing: ease});
    runs.push(a);
    a.onfinish = a.oncancel = function(){ runs = runs.filter(function(x){ return x !== a; }); if (done) done(); };
  }
  function box(el){ return shownEl(el) ? el.getBoundingClientRect() : null; }
  /* 바깥 문서의 줄 — 폰 껍데기(`wdStage`)와 대화 목록(`wdPlainRow`). 없거나 못 읽는 창이면 할 일이 없다 */
  function outer(v){
    var P = window.parent;
    if (P === window) return;
    try { if (P.wdPlainRow && P.wdPlainRow.focused) P.wdPlainRow.focused(v); } catch (e) {}
    try { P.wdStage.here(); } catch (e) {}
  }
  function swap(quiet){
    runs.slice().forEach(function(a){ a.cancel(); });
    var end = api.atEnd(), was = !on && kept && api.standing() && kept.el.isConnected ? kept : null, a = was ? was.el : anchor(end), y0 = a ? yOf(a) : 0, want = was ? was.y : y0, still = quiet || calm(), t0 = top(), h0 = box(hd), d0 = box(dock), sh, h1, d1;
    if (on && !still) root.classList.add('tk-fgo');        /* 걷히는 두 줄이 자리를 내준 채 0.3초 더 보인다 */
    H.classList.toggle('focus-on', on);
    bar.hidden = !on;
    carry();
    line.classList.remove('peek');
    outer(on);
    api.refit(end);
    /* 아래에 남은 글이 는 높이보다 적으면 읽던 줄이 어쩔 수 없이 내려온다 — 나갈 때 돌려놓으려고 처음 높이를 든다 */
    kept = null;
    if (a && !end) { body.scrollTop += yOf(a) - want; api.stand(); if (on && Math.abs(yOf(a) - y0) >= 0.5) kept = {el: a, y: y0}; }
    eat = Date.now() + K().again;                          /* 나가기 자리에는 「조수」가 온다 — 빠른 둘째 누름을 먹는다 */
    if (still) return;
    sh = a ? y0 - yOf(a) : 0;
    var flow = body.firstElementChild;
    if (flow && Math.abs(sh) > 1) { api.sway(flow); run(flow, sh, 0, 'cubic-bezier(0.2,0,0,1)', function(){ api.sway(null); }); }
    var bye = function(){ root.classList.remove('tk-fgo'); };
    if (on) {
      if (h0 && (h1 = box(hd))) run(hd, t0 + h0.top - top() - h1.top, -h0.height, 'cubic-bezier(0.2,0,0,1)');
      if (d0 && (d1 = box(dock))) run(dock, t0 + d0.bottom - top() - d1.bottom, d0.height, 'cubic-bezier(0.2,0,0,1)', bye); else bye();
    } else {
      bye();
      if ((h1 = box(hd))) run(hd, -h1.height, 0, 'cubic-bezier(0.05,0.7,0.1,1)');
      if ((d1 = box(dock))) run(dock, d1.height, 0, 'cubic-bezier(0.05,0.7,0.1,1)');
    }
  }
  function rows(){ return !!body.querySelector('.sc-log>:not(.older,.seam,.hist)'); }      /* 이력 줄만 있으면 읽을 글이 아니다 */
  function can(){
    return !on && rows() && !api.busy() && !H.classList.contains('here-on') && !root.classList.contains('tk-dedit')
      && ![].some.call(root.querySelectorAll('.tk-mnav,.tk-fnav'), function(x){ return !x.hidden; });
  }
  function hist(){ if (window.wdBack) window.wdBack.panel(bar, function(){ leave('back'); }, function(){ return on; }); }
  function enter(){
    if (!can()) return;
    if (dc()) dc().fold();
    if (dock && dock.contains(document.activeElement)) document.activeElement.blur();
    on = true; called = null;
    api.focus({dot: dot, look: paint});
    swap();
    hist();
    if (!phone()) flow();
  }
  /* how — out·key·back(뒤로·링크)·line(줄을 눌렀다)·write·card(카드가 펴지는 중)·page(되살아난 문서) */
  function leave(how){
    if (!on) return;
    var mine = bar.contains(document.activeElement) || document.activeElement === document.body;
    on = false;
    clearTimeout(peekT);
    api.focus(null);
    swap(how === 'page');
    hist();
    if (how === 'write') { var ta = api.write(); if (ta) ta.focus({preventScroll: true}); }     /* 누른 그 순간이라야 폰 자판이 뜬다 */
    else if (mine && !phone()) flow();
    if (dc() && how !== 'card' && how !== 'page') dc().rest(how);
  }
  function press(){
    if (act === 'dec') leave('line');
    else if (act === 'ask' || act === 'see') { leave('out'); var c = q('.sc-midslot .cq'); if (c && c.scrollIntoView) c.scrollIntoView({block: 'nearest'}); }
    else if (act === 'reload') api.refresh();
  }

  window.addEventListener('click', function(e){
    if (Date.now() < eat && e.isTrusted && e.detail) { e.preventDefault(); e.stopImmediatePropagation(); }
  }, true);
  root.addEventListener('click', function(e){
    var t = e.target, b = t && t.closest ? t.closest('[data-fo]') : null, k = b && b.getAttribute('data-fo');
    if (k) {
      if (b.getAttribute('aria-disabled') === 'true') return;
      if (k === 'in') enter(); else if (k === 'out') leave('out'); else if (k === 'write') leave('write'); else press();
      return;
    }
    if (CALL && on && body.contains(t) && !t.closest(LIVE) && !String(window.getSelection ? getSelection() : '')) peek();
  });
  /* Esc — 다른 문서 듣개(뜬 것과 키 층)가 다 비킨 뒤, 창 거품 단계(이슈 창 닫기)보다 먼저. 단축키를 꺼도 듣는다 */
  function esc(e){
    var K0 = window._kb0;
    if (!on || e.key !== 'Escape' || e.defaultPrevented || e.isComposing || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey) return;
    if (K0 && ((K0.isEdit && K0.isEdit(e.target)) || (K0.layered && K0.layered()))) return;
    e.preventDefault(); leave('key');
  }
  document.addEventListener('DOMContentLoaded', function(){ document.addEventListener('keydown', esc); });
  window.addEventListener('pagehide', function(){ if (on) outer(false); });      /* 켠 채 다른 대화로 갈렸다 — 목록의 탭 줄이 걷힌 채 남지 않게 */
  window.addEventListener('pageshow', function(e){ if (e.persisted) leave('page'); });
  /* 읽을 글이 없으면 들어가는 단추가 없다 */
  function sync(){
    var has = rows();
    [].forEach.call(root.querySelectorAll('[data-fo=in]'), function(b){ b.hidden = !has; b.removeAttribute('aria-disabled'); });
  }
  root.addEventListener('tk:frag', sync);
  root.addEventListener('dc:left', repaint);
  if (body.querySelector('.sc-log')) sync();      /* 첫 조각이 이 스크립트보다 먼저 왔다 */
  window.wdTalkFocus = {on: function(){ return on; }, can: can, set: function(v){ if (v) enter(); else leave('key'); }, leave: leave};
})();
