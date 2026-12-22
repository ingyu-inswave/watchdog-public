/* 설정 화면의 필터 엔진(이슈 #20485 6-1, 시안 판단 6·8·10~15·31·42~45·88~91) — `web/filterbox.js`(칸 공용)·`web/fboxmenu.js`(필터
   메뉴)·`web/landing.js`(착지) 뒤, `web/settings.js`(저장 줄) 앞에 실린다. 마크업은 `settings_page.render_page` 가 그린다.
   - 항목은 칸 한 줄(`.set-row[data-at]`)과 폼 밖 카드(`[data-item]`)다. 낱말마다 이름·키·카드 제목·보기·설명 차례로 가장 앞 칸을 찾고
     그중 가장 뒤 값이 등급이다 — 검색 창의 화면 목록(`findlist.match_rank`)과 같은 규칙이고, 정규화(`norm`)는 `findlist.NORM_JS` 글자 그대로다.
   - 필터가 걸린 동안 카드와 칸을 등급 차례로 세운다(CSS `order` — DOM 차례, 곧 폼 제출 차례는 그대로). 안 맞은 것은 `data-wd-fout` 로만
     숨어 폼에 남는다. 착지한 칸(뿌리 `data-at`)·저장이 거절한 칸(`.set-bad`)·저장 줄이 데려간 칸(`show`)은 늘 보인다.
   - 절로 가기: 1180px 이상은 왼쪽 절 목록의 지금 절로 초점, 그 밑은 그 목록을 복제한 판이다(폰은 아래에서 오르고, 마우스는 칸 밑에 선다).
   - 「팀이 정한 칸」(`t`, 이슈 #20575)은 팀에 이어진 콘솔에만 있다(뿌리 `data-t`) — 「공장값과 다름」과 한 번에 하나만 켜진다. 머리의 보기 단추
     (`[data-tl]`)와 폰 「이 화면」 칸(`data-pact="team"`)도 같은 상태를 바꾼다. 켜진 동안에는 방금 풀어 되돌리기가 선 칸도 남는다.
   - 「공장값과 다름」이 켜진 동안(이슈 #20509) `data-fkeep` 카드(「공장값 바꾸기」)는 맨 앞에 남고 맞은 수에는 안 든다. 방금 공장값을 따른 칸
     (`.set-fac.done`)은 다시 거를 때까지 남는다 — 거기 「되돌리기」가 있다.
   - 밖에 내는 것: `window.wdSetFind = {apply(q, c), state(), show(칸 줄), rerun()}`. 거를 때마다 저장 줄(`window.wdSetBar`)을 다시 세게 한다. */
(function(){
  var root = document.querySelector('[data-set-root]'), main = root && root.querySelector('.set-main'),
      inp = root && root.querySelector('[data-set-find]');
  if (!main || !inp || !window.wdFilter || window.wdSetFind) return;
  var norm = function(t){return String(t==null?'':t).toLowerCase().replace(/[\s_./`-]+/g,' ').trim();};
  var FIELDS = ['data-fn', 'data-fk', 'data-fc', 'data-fo', 'data-fh'], STEP = 1000;
  var line = inp.closest('[data-wd-fline]'), bar = inp.closest('.set-find'), toc = root.querySelector('[data-set-toc]');
  var c = root.getAttribute('data-c') === '1', at = root.getAttribute('data-at') || '';
  var team = root.hasAttribute('data-t'), t = team && root.getAttribute('data-t') === '1', tall = root.querySelector('[data-tall]');
  var pins = [], gone = [], hits = [], last = null, seen = null, api = null;

  function list(el, sel){ return Array.prototype.slice.call(el.querySelectorAll(sel)); }
  function comma(n){ return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ','); }
  function mq(q){ return !!(window.matchMedia && window.matchMedia(q).matches); }
  function wide(){ return mq('(min-width:1180px)'); }
  function phone(){ return mq('(max-width:1179px) and (pointer:coarse)'); }      /* web/sheet.js 와 같은 질의 */
  function drawn(el){ return el.getClientRects().length > 0; }
  /* 문서가 그려지지 않았으면(셸의 숨은 칸) 크기로 못 가린다 — 모두 선 것으로 친다 */
  function painted(){ return drawn(root); }
  function out(el, on){ if (on) el.setAttribute('data-wd-fout', ''); else el.removeAttribute('data-wd-fout'); }

  /* ── 맞춤 ── */
  function cards(){ return list(main, '[data-card]'); }
  function itemsOf(card){ return card.hasAttribute('data-item') ? [card] : list(card, '.set-row[data-at]'); }
  function rank(ws, x, card){
    var fs = FIELDS.map(function(k){ return x.getAttribute(k) || (k === 'data-fc' && x !== card ? card.getAttribute('data-card') : '') || ''; }), r = 0;
    for (var i = 0; i < ws.length; i++) {
      for (var j = 0; j < fs.length && fs[j].indexOf(ws[i]) < 0; j++);
      if (j === fs.length) return null;
      r = Math.max(r, j);
    }
    return r;
  }
  function kept(x){ return (!!at && x.getAttribute('data-at') === at) || x.classList.contains('set-bad') || pins.indexOf(x) >= 0
    || (t && !!x.querySelector('.tm.done')) || (c && gone.indexOf(x) < 0 && !!x.querySelector('.set-fac.done')); }

  function apply(q){
    var ws = norm(q).split(' ').filter(Boolean), on = ws.length > 0 || c || t, shown = [], per = {}, all = painted(), n = 0, key = (t ? 't' : c ? '1' : '0') + ws.join(' ');
    /* 찾는 말이나 필터가 바뀌었다 — 방금 따른 칸을 붙들던 것은 여기까지다 */
    if (seen !== key) gone = list(main, '.set-fac.done').map(function(x){ return x.closest('.set-row'); });
    function pinned(card){ return c && card.hasAttribute('data-fkeep'); }
    cards().forEach(function(card, i){
      var best = null;
      per[card.id] = 0;
      if (pinned(card)) { out(card, false); card.style.order = '-1'; return; }
      itemsOf(card).forEach(function(x, j){
        var r = rank(ws, x, card), hit = r !== null && (!c || x.hasAttribute('data-fd')) && (!t || x.hasAttribute('data-ft')), see = (hit || kept(x)) && !x.hidden;
        if (!hit) r = FIELDS.length;
        if (x !== card) { out(x, on && !see); x.style.order = on ? String(r * STEP + j) : ''; }
        if (!see) return;
        best = best === null ? r : Math.min(best, r);
        shown.push({el: x, card: card, i: i, r: r, j: j});
      });
      out(card, on && best === null);
      card.style.order = on && best !== null ? String(best * STEP + i) : '';
      shown.forEach(function(h){ if (h.card === card) h.top = best; });
    });
    shown = shown.filter(function(h){ return !all || drawn(h.el); });           /* 데스크톱의 「폰」 카드는 CSS 로 숨는다 — 세지 않는다 */
    shown.sort(function(a, b){ return on ? a.top - b.top || a.i - b.i || a.r - b.r || a.j - b.j : a.i - b.i || a.j - b.j; });
    shown.forEach(function(h){ per[h.card.id]++; n++; });
    cards().forEach(function(card){
      var hn = card.querySelector('.set-hn');
      if (hn) { hn.textContent = on ? comma(per[card.id]) + '건' : ''; hn.hidden = !on || pinned(card); }
    });
    tocLinks().forEach(function(a){
      var id = a.getAttribute('data-toc'), k = per[id] || 0, tn = a.querySelector('.set-tn'), el = document.getElementById(id), pin = !!el && pinned(el);
      out(a, on && !k && !pin);
      if (tn) { tn.textContent = on ? comma(k) : ''; tn.hidden = !on || pin; }
      if (el && !el.hasAttribute('data-card')) out(el, on);                       /* 못 읽은 카드(한 줄 대역)는 항목이 없다 */
    });
    if (on) main.setAttribute('data-filtering', ''); else main.removeAttribute('data-filtering');
    hits = shown;
    /* 내려 읽다가 거르면 가장 잘 맞은 칸이 화면 위쪽 밖에 있다 — 목록 머리로 올린다 */
    if (seen !== null && seen !== key && main.getBoundingClientRect().top < 0) window.scrollTo(0, (window.scrollY || 0) + main.getBoundingClientRect().top);
    seen = key;
    if (team) {
      /* 팀 칸 보기는 고치러 오는 자리라 바꾼 칸이 없어도 저장 줄이 선다(web/settings.css) */
      if (t && n) main.setAttribute('data-team', ''); else main.removeAttribute('data-team');
      if (tall) tall.hidden = !(t && !n && !ws.length);                         /* 빈 보기의 다음 동작 「전체 보기」 */
    }
    if (window.wdSetBar) window.wdSetBar();
    watch();
    last = {n: n, on: c || t};
    if (!n && !ws.length && (c || t)) last.zero = t ? '팀이 정한 칸이 없다' : '공장값과 다른 항목이 없다';
    return last;
  }

  /* ── 값 칸으로 ── */
  function ctl(x){
    if (!x.hasAttribute('data-item')) return x.querySelector('.set-v select') || x.querySelector('.set-v input') || x.querySelector('.tm-b') || x;      /* 잠긴 칸은 팀 줄 */
    var l = list(x, 'a[href]').concat(list(x, 'button'), list(x, 'input')).filter(function(e){ return e.type !== 'hidden' && !e.disabled && drawn(e); });
    return l[0] || x;
  }
  function focus(el){
    if (!/^(A|BUTTON|INPUT|SELECT|TEXTAREA)$/.test(el.tagName) && !el.hasAttribute('tabindex')) {
      el.setAttribute('tabindex', '-1');                     /* 초점이 떠나면 뗀다 — 안 떼면 카드 안을 누를 때마다 카드가 초점을 받는다 */
      el.addEventListener('blur', function(){ el.removeAttribute('tabindex'); }, {once: true});
    }
    el.focus({preventScroll: true});
  }
  function first(){
    if (!hits.length) return false;
    var x = hits[0].el, to = ctl(x);
    focus(to);
    (x.hasAttribute('data-item') ? to : x).scrollIntoView({block: 'nearest'});      /* 붙은 줄은 `scroll-margin` 이 비운다 */
    return true;
  }
  inp.addEventListener('keydown', function(e){
    if (e.isComposing || e.keyCode === 229 || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey) return;
    if (e.key !== 'ArrowDown' && !(e.key === 'Enter' && !inp.value.trim())) return;      /* 글이 있는 Enter 는 `eng.top` */
    if (first()) e.preventDefault();
  });
  /* 필터가 걸린 동안 값 칸·폼 밖 카드에서 Esc — 찾기 칸으로. 카드 안 접이·판의 Esc 는 그 층이 받는다 */
  main.addEventListener('keydown', function(e){
    var t = e.target;
    if (e.key !== 'Escape' || e.ctrlKey || e.metaKey || e.altKey || !main.hasAttribute('data-filtering')) return;
    if (!t.closest || bar.contains(t) || t.closest('details[open],[role=menu],[role=dialog]')) return;
    if (!t.closest('.set-row,[data-item]')) return;
    if (window._kb0 && !window._kb0.takeEsc(e)) return;
    e.preventDefault();
    inp.focus({preventScroll: true});
    if (!stuck()) inp.scrollIntoView({block: 'nearest'});
  });

  /* ── 절 목록과 절 판 ── */
  function tocLinks(){ return toc ? list(toc, '[data-toc]') : []; }
  function stuck(){ try { return window.getComputedStyle(bar).position === 'sticky'; } catch (_) { return false; } }
  var now = '', want = '', band = [], io = null, watched = [];
  function current(id){
    if (!id) return;
    now = id;
    tocLinks().forEach(function(a){
      if (a.getAttribute('data-toc') === id) a.setAttribute('aria-current', 'true'); else a.removeAttribute('aria-current');
    });
  }
  /* 지금 보는 절 — 찾기 줄 밑 띠에 걸친 카드 가운데 맨 위. 절을 눌러 갔으면 사람이 굴릴 때까지 누른 절이다(바닥의 짧은 카드는 띠까지 못 온다) */
  function look(){
    if (want) { current(want); return; }
    var best = null, top = 0;
    band.forEach(function(el){ var t = el.getBoundingClientRect().top; if (drawn(el) && (!best || t < top)) { best = el; top = t; } });
    if (best) current(best.id);
  }
  function watch(){
    if (!window.IntersectionObserver) return;
    if (!io) io = new window.IntersectionObserver(function(es){
      es.forEach(function(e){
        band = band.filter(function(x){ return x !== e.target; });
        if (e.isIntersecting) band.push(e.target);
      });
      look();
    }, {rootMargin: '-64px 0px -75% 0px'});
    var cs = cards();
    watched = watched.filter(function(x){ if (cs.indexOf(x) >= 0) return true; io.unobserve(x); band = band.filter(function(y){ return y !== x; }); return false; });
    cs.forEach(function(x){ if (watched.indexOf(x) < 0) { watched.push(x); io.observe(x); } });
  }
  ['wheel', 'touchmove', 'pointerdown'].forEach(function(t){ window.addEventListener(t, function(){ want = ''; }, {passive: true}); });
  window.addEventListener('keydown', function(e){ if (/^(Tab| |Page(Up|Down)|Home|End|Arrow(Up|Down))$/.test(e.key)) want = ''; }, true);

  function go(id){
    var el = document.getElementById(id);
    if (!el) return;
    want = id;
    current(id);
    focus(el);
    var y = (window.scrollY || 0) + el.getBoundingClientRect().top - (stuck() ? bar.offsetHeight : 0) - 8;
    if (window.wdLand) window.wdLand.scrollTo(y); else window.scrollTo(0, y);
    try { history.replaceState(history.state, '', location.pathname + location.search + '#' + id); } catch (_) { /* 주소만 못 남긴다 */ }
  }
  function follow(box, before){
    box.addEventListener('click', function(e){
      var a = e.target.closest ? e.target.closest('[data-toc]') : null;
      if (!a || e.defaultPrevented || e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
      e.preventDefault();
      if (before) before();
      go(a.getAttribute('data-toc'));
    });
  }
  if (toc) follow(toc);

  var panel = null, scrim = null, fresh = false;
  function isOpen(){ return !!panel && !panel.hidden; }
  function shut(back){
    if (!isOpen()) return;
    panel.hidden = scrim.hidden = true;
    if (back && window._kb0) window._kb0.giveBack(panel, line.querySelector('[data-wd-fmenu]'), inp);
  }
  function build(){
    scrim = document.createElement('div');
    scrim.className = 'set-tocs';
    panel = document.createElement('div');
    panel.className = 'set-tocp';
    panel.hidden = scrim.hidden = true;
    panel.setAttribute('role', 'dialog');
    panel.setAttribute('aria-label', '절로 가기');
    line.appendChild(scrim);
    line.appendChild(panel);
    follow(panel, function(){ shut(false); });
    panel.addEventListener('focusout', function(e){ if (e.relatedTarget && !panel.contains(e.relatedTarget)) shut(false); });
  }
  function openToc(){
    var ls = tocLinks().filter(function(a){ return !a.hasAttribute('data-wd-fout'); }), to = null;
    if (wide()) {
      ls = ls.filter(drawn);
      ls.forEach(function(a){ if (a.getAttribute('data-toc') === now) to = a; });
      if (to || ls[0]) (to || ls[0]).focus();
      return;
    }
    if (!panel) build();
    panel.textContent = '';
    var h = document.createElement('p');
    h.className = 'set-toch';
    h.setAttribute('aria-hidden', 'true');
    h.textContent = '절로 가기';
    panel.appendChild(h);
    ls.forEach(function(a){
      var x = a.cloneNode(true);
      panel.appendChild(x);
      if (a.getAttribute('data-toc') === now) to = x;
    });
    if (phone()) panel.setAttribute('aria-modal', 'true'); else panel.removeAttribute('aria-modal');
    panel.hidden = scrim.hidden = false;
    /* 여는 누름이 문서까지 올라와 바깥 누름으로 읽히지 않게 — 이 사건이 끝나면 푼다 */
    fresh = true;
    setTimeout(function(){ fresh = false; }, 0);
    to = to || panel.querySelector('[data-toc]');
    if (to) { to.focus({preventScroll: true}); to.scrollIntoView({block: 'nearest'}); }
  }
  document.addEventListener('click', function(e){ if (isOpen() && !fresh && !panel.contains(e.target)) shut(true); });
  window.addEventListener('keydown', function(e){
    if (!isOpen() || e.key !== 'Escape') return;
    if (window._kb0 && window._kb0.takeEsc(e)) { e.stopPropagation(); shut(true); }
  }, true);
  window.addEventListener('resize', function(){ if (wide()) shut(false); });
  var pact = root.querySelector('[data-pact=toc]');
  if (pact) pact.addEventListener('click', openToc);

  /* ── 칸·메뉴 잇기 ── */
  /* 주소 — `q`·`c`·`t` 만 남긴다. 착지 열쇠(`at`)와 저장 알림(`done`)은 한 번 쓰고 뗀다(새로 읽을 때 또 데려가거나 또 알리지 않게) */
  function url(q){
    var u = window.wdFilter.withQ(location.pathname + location.search, q), i = u.indexOf('?'), path = i < 0 ? u : u.slice(0, i);
    var ps = (i < 0 ? '' : u.slice(i + 1)).split('&').filter(function(p){ return p && !/^(c|at|done)(=|$)/.test(p) && !(team && /^t(=|$)/.test(p)); });
    if (c) ps.push('c=1');
    if (t) ps.push('t=1');
    return path + (ps.length ? '?' + ps.join('&') : '') + location.hash;
  }
  var eng = {
    apply: apply,
    url: url,
    names: function(){
      var els = [], cs = [];
      hits.forEach(function(h){
        if (cs.indexOf(h.card) < 0) {
          cs.push(h.card);
          els = els.concat(list(h.card, '.card-title'), list(h.card, '.mset-head h2'), list(h.card, '.set-lead'));
        }
        els = els.concat(h.el === h.card ? list(h.el, '.meta') : list(h.el, '.flabel').concat(list(h.el, '.set-h .meta')));
      });
      return els.filter(function(x, i){ return els.indexOf(x) === i; });
    },
    top: function(){ return first() ? false : null; }          /* 맞은 칸이 없으면 공용대로 검색 창을 연다 */
  };
  /* 메뉴의 두 필터 — 하나를 켜면 다른 하나는 꺼진다 */
  function put(k, on){
    if (k === 'c') { c = !!on; if (c) off('t'); } else if (team) { t = !!on; if (t) off('c'); }
    root.setAttribute('data-c', c ? '1' : '0');
    if (!team) return;
    root.setAttribute('data-t', t ? '1' : '0');
    list(root, '.tl-s [data-tl]').forEach(function(b){ b.setAttribute('aria-pressed', (b.getAttribute('data-tl') === 'team') === t ? 'true' : 'false'); });
    var f = document.querySelector('[data-fab-pact="team"]');                    /* 폰 「이 화면」 칸의 눌린 상태 */
    if (f) f.setAttribute('aria-pressed', t ? 'true' : 'false');
  }
  function off(k){
    if (k === 'c' ? !c : !t) return;
    if (k === 'c') c = false; else t = false;
    if (window.wdFMenu) window.wdFMenu.set(line, k, false);
  }
  /* 보기 단추·「이 화면」 칸 — 「전체」는 두 필터를 다 끈다 */
  function pickTeam(on){
    if (!on) off('c');
    put('t', on);
    if (window.wdFMenu) window.wdFMenu.set(line, 't', t);
    api.run(); api.flush();
  }
  if (team) root.addEventListener('click', function(e){
    var b = e.target.closest ? e.target.closest('[data-tl],[data-tall],[data-pact=team]') : null;
    if (!b) return;
    pickTeam(b === tall ? false : b.hasAttribute('data-tl') ? b.getAttribute('data-tl') === 'team' : !t);
    if (b === tall) inp.focus({preventScroll: true});                                  /* 누른 단추가 사라진다 */
  });
  if (line) line.addEventListener('wd:fmenu', function(e){
    var d = e.detail || {};
    if (d.key === 'toc') openToc();
    else if (d.key === 'c' || d.key === 't') { put(d.key, d.on); api.run(); api.flush(); }
  });

  /* 전체 수 — 서버 수는 기기를 모른다. 폰에만 서는 「폰」 카드와 감춘 줄을 이 기기에 선 대로 다시 센다(판단 47·71) */
  if (painted()) {
    var sum = cards().reduce(function(s, card){ return s + itemsOf(card).filter(drawn).length; }, 0), tn = root.querySelector('[data-tl=all] .num');
    inp.setAttribute('data-wd-total-all', String(sum));
    if (tn) tn.textContent = sum;                                             /* 보기 단추 「전체 N」 도 같은 수다 */
  }
  api = window.wdFilter.mount(inp, eng);

  window.wdSetFind = {
    apply: function(q, on){
      if (on !== undefined) { put('c', on); if (window.wdFMenu) window.wdFMenu.set(line, 'c', c); }
      api.set(q);
      return last;
    },
    state: function(){ return {q: api.q(), c: c, t: t}; },
    rerun: function(){ if (main.hasAttribute('data-filtering')) api.run(); },      /* 칸 줄을 갈아 끼웠다(web/setrow.js) */
    show: function(row){ if (pins.indexOf(row) < 0) pins.push(row); api.run(); }
  };

  /* 폼 밖 카드를 갈아 끼우면(`web/mylinks.js`) 새 카드에도 같은 필터를 건다 */
  if (window.MutationObserver) new window.MutationObserver(function(){ if (main.hasAttribute('data-filtering')) api.run(); else watch(); }).observe(main, {childList: true});

  /* ── 착지(판단 31) ── */
  if (at) {
    var land = list(main, '[data-at]').filter(function(x){ return x.getAttribute('data-at') === at; })[0];
    if (land) {
      if (land.hidden) { land.hidden = false; apply(api.q()); }
      want = (land.closest('[data-card]') || land).id;                         /* 지금 절은 착지한 칸의 절 — 앞 카드 꼬리가 띠에 걸려도 */
      current(want);
      var to = ctl(land);
      if (to.classList.contains('tm-b')) to.classList.add('tipoff');           /* 잠긴 칸 — 착지 초점이 띄운 풍선이 바로 위 값을 덮고 폰에서는 잘린다(#20576). 초점이 떠나면 tip.js 가 뗀다 */
      if (window.wdLand) window.wdLand.mark(land, to);
    }
  }
  if (/[?&](at|done)=/.test(location.search)) try { history.replaceState(history.state, '', url(api.q())); } catch (_) { /* 주소만 그대로다 */ }
})();
