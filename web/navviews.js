/* 폰 하단 칸으로 보기 바꾸기(이슈 #20564) — 켜진 칸을 다시 누르면 그 화면의 다음 보기, 길게 누르면 보기 고르개(web/navpick.js), 켜진 칸 아래 점이 지금
   몇째인지. 정본은 specs/2026-12-21-bottom-nav-20564-mockups/decisions.md 판단 1~7·18·19·9절이다. 접힌 메뉴의 하단 줄(`body>nav[data-retap]`)에만 선다.

   보기 목록은 칸의 `data-views`(`ui.set_nav_views` 가 등록한 `[[주소, 이름], …]`)이고, 지금 보기는 그 화면 보기 줄(`[data-viewbar]`)의 켜진 칸(칩, 이슈 화면은
   제목 탭)이다. 보기를 바꾸는 것은 그 줄의 칸을 누르는 것과 같다 — 거르기 글(`data-keepq`)이나 일정의 폰 주소처럼 칸에 걸린 손잡이가 그대로 돈다. 누르는 즉시 켜진
   칸이 옮고 목록은 흐리게(`.vwait`) 남는다. 받는 동안 또 누르면 옮긴 칸에서 다음을 세고, 브라우저가 앞 이동을 버린다.

   셸 번들과 폰 단계 껍데기 문서(stageshell.py)가 함께 싣는다. 하단 줄이 선 문서 하나가 받는다:
     끈 폰(이 파일)      켜진 칸의 주소에 서 있으면 위 규칙, 하위 화면이면 링크 그대로. 칸은 링크라 뒤로는 보기를 하나씩 거스른다(칸을 누른 것과 같다)
     껍데기(web/stage.js) `switchTab`·`viewPick` 이 맨 칸 문서의 줄을 읽고 누른다. 칸 안 replace 라 뒤로가 보기마다 쌓이지 않는다
   DOM 없는 판정은 `pure` 다(tests/test_navviews.py). */
(function(){
  if (typeof window === 'undefined' || window.wdNavViews) return;
  var W = window, ENTER = 'wd.nav.enter', ENTER_MS = 10000, DESC = '길게 누르면 보기를 고른다';      /* 켜지지 않은 칸의 설명 — ui._team_nav 와 같은 글 */

  /* ── 순수 판정 ── */
  /* 켜진 칸을 다시 눌렀다 — deep: 안쪽 화면인가, bar: 보기 줄이 있나, shown: 그 줄이 절반 넘게 보이나, mode: 설정 `nav.retap` */
  function retap(st){ return st.deep ? 'first' : !st.bar || !st.shown || st.mode === 'top' ? 'top' : 'next'; }
  function next(i, n){ return (i + 1) % n; }
  function shown(r, vh){ return Math.min(r.bottom, vh) - Math.max(r.top, 0) > (r.bottom - r.top) / 2; }
  /* 막 들어온 뒤의 둘째 누름인가 — 두 번 눌림으로 보기가 바뀌지 않게 치지 않는다(판단 6) */
  function early(at, now, again){ return !!at && now - at >= 0 && now - at < again; }
  function query(u){ var q = String(u).split('#')[0].split('?')[1]; return q ? q.split('&') : []; }
  /* 주소가 가리키는 보기 — 질의가 모두 든 것, 없으면 질의 없는 첫 보기. 길이 다르면 -1 */
  function at(views, url){
    var i, base = -1, q = query(url), v, p = String(url).split(/[?#]/)[0];
    for (i = 0; i < views.length; i++) {
      if (views[i][0].split('?')[0] !== p) continue;
      v = query(views[i][0]).filter(function(x){ return x !== 't=work'; });      /* `t=work` 는 맨 주소와 같은 보기다(이슈 #20619) */
      if (!v.length) { if (base < 0) base = i; continue; }
      if (v.every(function(x){ return q.indexOf(x) >= 0; })) return i;
    }
    return base;
  }
  /* 읽는 이름과 설명(9절) — v {i, names}, cnt 는 메뉴 숫자의 말(「볼 것 3건」) */
  function say(name, v, cnt){ return name + (v.i < 0 ? '' : ' — ' + v.names[v.i] + ', ' + v.names.length + '칸 가운데 ' + (v.i + 1) + '째') + (cnt ? ' — ' + cnt : ''); }
  function tell(v){ return '다시 누르면 ' + v.names[next(v.i, v.names.length)] + ', ' + DESC; }
  var pure = {retap: retap, next: next, shown: shown, early: early, at: at, say: say, tell: tell, DESC: DESC};
  if (typeof document === 'undefined') { W.wdNavViews = {pure: pure}; return; }

  var D = document, NAV = 'body>nav[data-retap]', on = null, mo = null, moved = [], enterAt = 0;
  var MQ = W.matchMedia ? matchMedia('(max-width:1179px) and (pointer:coarse)') : null;
  function K(n){ var f = W.esqFeel; return f && f.K[n] != null ? f.K[n] : {again: 600}[n]; }
  function phone(){ return !!(MQ && MQ.matches); }
  function shell(){ return !!(D.body && D.body.classList.contains('stage-shell')) && W.wdStageShell; }
  function kid(el, cls){ var c = el.children, i; for (i = 0; i < c.length; i++) if (c[i].classList.contains(cls)) return c[i]; return null; }
  function attr(el, k, v){ if (v == null) el.removeAttribute(k); else if (el.getAttribute(k) !== v) el.setAttribute(k, v); }
  function views(a){ try { return JSON.parse(a.getAttribute('data-views') || '[]'); } catch (e) { return []; } }
  function nameOf(a){ var s = a.querySelector('.ntl'); return (s && (s.title || s.textContent) || '').trim(); }

  /* ── 보기 줄 — w 는 그 줄이 선 문서의 창(껍데기면 칸 창) ── */
  function text(chip){ return Array.prototype.map.call(chip.childNodes, function(n){ return n.nodeType === 3 ? n.data : ''; }).join('').trim(); }
  /* 이슈 화면의 보기 줄은 제목 줄 탭(#20619)이다 — 도는 것은 `data-view-tab` 둘(작업·만든 순)뿐이고, 그 밖의 탭에 서 있으면 i = -1 이라
     다음이 첫 칸(작업)이다. 단계 칸에서는 탭 줄이 감춰져 있어(껍데기 면 줄이 대신 선다) 보임을 가리지 않는다 */
  function bar(w){
    var el = w.document.querySelector('[data-viewbar]'), cs, i = -1, tabs;
    if (!el) return null;
    cs = Array.prototype.slice.call(el.querySelectorAll('a[data-view-tab]'));
    tabs = cs.length > 0;
    if (!tabs) cs = Array.prototype.filter.call(el.querySelectorAll('a.chip[href]'), function(c){ return c.getClientRects().length; });
    if (cs.length < 2) return null;
    cs.forEach(function(c, k){ if (tabs ? c.getAttribute('aria-selected') === 'true' : c.classList.contains('on')) i = k; });
    return {el: el, chips: cs, i: i, names: cs.map(text), tabs: tabs, lit: tabs ? el.querySelector('a[aria-selected="true"]') : null};
  }
  /* 칩 줄만 잰다 — 결정 화면은 거르기 칸도 이 줄 안에 있다 */
  function seen(w, b){
    var r;
    /* 탭 줄은 줄째로 잰다. 감춘 줄(단계 칸)은 문서 맨 위의 44px 줄로 친다 — 굴려 내렸으면 맨 위로가 먼저다 */
    if (b.tabs && !b.el.getClientRects().length) return shown({top: -w.scrollY, bottom: 44 - w.scrollY}, w.innerHeight);
    r = (b.tabs ? [b.el] : b.chips).map(function(c){ return c.getBoundingClientRect(); });
    return shown({top: Math.min.apply(null, r.map(function(x){ return x.top; })), bottom: Math.max.apply(null, r.map(function(x){ return x.bottom; }))}, w.innerHeight);
  }
  /* 탭 줄은 `aria-selected` 하나를 옮긴다 — `a` 가 없으면(켜진 탭이 없던 화면) 모두 끈다 */
  function select(el, a){ Array.prototype.forEach.call(el.querySelectorAll('a[role="tab"]'), function(x){ x.setAttribute('aria-selected', x === a ? 'true' : 'false'); }); }
  /* 켜진 칸을 옮긴다 — 표지(`on`·`aria-current`)와 체크 아이콘 */
  function light(b, i){
    if (b.tabs) { select(b.el, b.chips[i]); return; }
    var a = b.chips[b.i], c = b.chips[i], ck = a && a.querySelector('.msr'), cur = a && a.getAttribute('aria-current') || 'page';
    if (a) { a.classList.remove('on'); a.removeAttribute('aria-current'); }
    c.classList.add('on'); c.setAttribute('aria-current', cur);
    if (ck) c.insertBefore(ck, c.firstChild);
  }
  /* 목록 — 보기 줄이 선 도구줄 뒤로 이어지는 것들. 문서 몸의 하단 줄부터는 틀이다 */
  function dim(b){
    var e = b.tabs ? b.el.ownerDocument.querySelector('.wf-bar') || b.el.closest('.top') || b.el : b.el.closest('.wf-bar') || b.el, x, out = [];
    for (; e && e !== e.ownerDocument.body; e = e.parentElement)
      for (x = e.nextElementSibling; x && x.tagName !== 'NAV'; x = x.nextElementSibling) if (!x.classList.contains('vwait')) { x.classList.add('vwait'); out.push(x); }
    return out;
  }
  function buzz(){ try { if (navigator.vibrate) navigator.vibrate(8); } catch (e) { /* 진동 없음 */ } }
  /* 누를 때 옮긴 것을 되돌린다 — 흐림을 걷고 켜진 칸을 앞 칸으로 */
  function undo(w, m){
    var b = bar(w), k = moved.indexOf(m);
    if (k >= 0) moved.splice(k, 1);
    m.dim.forEach(function(x){ x.classList.remove('vwait'); });
    if (b && b.tabs) select(b.el, m.lit);
    else if (b && m.was >= 0 && m.was !== b.i) light(b, m.was);
  }
  /* 칩을 눌러 보기를 바꾼다. 이동이 시작되지 않았으면(칩의 click 이 앞에서 삼켜졌거나, 떠남을 막아 사람이 「머무르기」를 골랐거나) 옮긴 것을 되돌리고
     `undone` 을 부른다 — 안 그러면 줄·점·흐림이 바뀐 채 굳는다 */
  function press(w, i, undone){
    var b = bar(w), was, c, hit = false, m;
    if (!b || !b.chips[i]) return;
    was = b.i;
    if (i !== was) light(b, i);
    m = {was: was, lit: b.lit, dim: dim(b)};
    if (w === W) moved.push(m);
    c = b.chips[i];
    function seen(){ hit = true; }
    function stay(e){ setTimeout(function(){ if (e.defaultPrevented) back(); }, 0); }      /* 막은 뒤의 결과는 알려 주지 않는다 — 막았으면 머무른 것으로 본다 */
    function back(){ undo(w, m); if (undone) undone(); }
    c.addEventListener('click', seen, {once: true});
    w.addEventListener('beforeunload', stay, {once: true});
    setTimeout(function(){ c.removeEventListener('click', seen); w.removeEventListener('beforeunload', stay); }, 2000);
    c.click();
    if (!hit) back();
  }

  /* ── 점과 읽는 이름 — a 는 켜진 칸, v {i, names}. v 가 없으면 걷는다 ── */
  function label(){
    if (!on) return;
    var c = kid(on.a, 'mcnt');
    attr(on.a, 'aria-label', say(nameOf(on.a), on.v, c && c.getAttribute('data-say')));
    attr(on.a, 'aria-description', tell(on.v));
  }
  function show(a, v){
    var d, k, n = v ? v.names.length : 0;
    if (on && (!v || on.a !== a)) {
      if ((d = kid(on.a, 'vdots'))) d.remove();
      attr(on.a, 'aria-label', null); attr(on.a, 'aria-description', DESC);
      on = null; if (mo) mo.disconnect();
    }
    if (!v) return;
    d = kid(a, 'vdots');
    if (!d) { d = D.createElement('span'); d.className = 'vdots'; d.setAttribute('aria-hidden', 'true'); a.appendChild(d); }
    while (d.children.length < n) d.appendChild(D.createElement('i'));
    while (d.children.length > n) d.lastChild.remove();
    for (k = 0; k < n; k++) d.children[k].classList.toggle('on', k === v.i);
    if (!on && W.MutationObserver) { mo = mo || new MutationObserver(label); mo.observe(a, {childList: true}); }      /* 메뉴 숫자가 늦게 오거나 바뀐다 */
    on = {a: a, v: v};
    label();
  }

  /* ── 끈 폰 ── */
  function pathOf(a){ return a.pathname; }
  /* 그 칸의 화면에 서 있다 — 주소가 같거나, 그 칸의 보기 줄이 이 문서에 있다(이슈 탭 줄의 `data-viewbar="issues"` — 칸 주소의 끝 마디. 스카이라인은 주소가 다르다) */
  function here(a){
    var el, v;
    if (!a.classList.contains('on')) return false;
    if (pathOf(a) === location.pathname) return true;
    el = D.querySelector('[data-viewbar]'); v = el && el.getAttribute('data-viewbar');
    return !!v && pathOf(a).slice(-v.length - 1) === '/' + v;
  }
  function store(v){ try { if (v) sessionStorage.setItem(ENTER, JSON.stringify(v)); else { v = JSON.parse(sessionStorage.getItem(ENTER) || 'null'); sessionStorage.removeItem(ENTER); return v; } } catch (e) { return null; } }
  function leaving(a){ store({t: Date.now(), p: pathOf(a)}); }
  function paint(){
    var n = D.querySelector(NAV), a = n && n.querySelector('a.on[data-views]'), b = a && here(a) && n.getAttribute('data-retap') === 'view' ? bar(W) : null;
    show(a, b && {i: b.i, names: b.names});
  }
  function go(i){ buzz(); press(W, i, paint); paint(); }
  function top(){ W.scrollTo({top: 0, behavior: W.esqFeel && W.esqFeel.still() ? 'auto' : 'smooth'}); }
  /* 문서의 click 끝에서 받는다 — 시트를 끌어 올리고 뗀 click 은 web/sheet.js 가, 고르개를 띄우고 뗀 click 은 web/navpick.js 가 앞에서 삼킨다 */
  D.addEventListener('click', function(e){
    var a = e.target && e.target.closest ? e.target.closest(NAV + ' a[href]') : null, b, r;
    if (!a || e.defaultPrevented || shell() || !phone() || a.hasAttribute('data-swopen') || e.button > 0 || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    if (!here(a)) { leaving(a); return; }
    b = bar(W);
    if (!b && location.search !== a.search) { leaving(a); return; }      /* 보기 줄이 없는 면(스카이라인)이나 거른 화면 — 링크대로 첫 화면으로 */
    e.preventDefault();
    if (early(enterAt, Date.now(), K('again'))) return;
    r = retap({deep: false, bar: !!b, shown: !!b && seen(W, b), mode: a.parentNode.getAttribute('data-retap')});
    if (r === 'next') go(next(b.i, b.chips.length)); else top();
  });
  /* 뒤로 와서 되살아난 문서 — 누를 때 먼저 옮긴 것을 되돌린다 */
  W.addEventListener('pageshow', function(e){
    if (!e.persisted) return;
    moved.slice().reverse().forEach(function(m){ undo(W, m); });
    if (!shell()) paint();
  });

  /* ── 보기 고르개 ── */
  /* 그 칸 화면의 지금 보기 — 문서가 없어 모르면 -1 */
  function now(a){
    var s = shell(), b;
    if (s) return s.viewAt(a.getAttribute('href'), views(a));
    b = here(a) ? bar(W) : null;
    return b ? b.i : -1;
  }
  function pick(a, i){
    var s = shell(), u = views(a)[i][0], b;
    if (s) { s.viewPick(a.getAttribute('href'), i, u); return; }
    b = here(a) ? bar(W) : null;
    if (b) { if (b.i !== i) go(i); return; }
    leaving(a);
    location.href = W.__off ? W.__off(u) : u;
  }
  function cell(t){ return phone() ? t.closest(NAV + ' a[data-views]') : null; }
  if (W.wdNavPick) W.wdNavPick.hold({find: cell, open: function(a, held){
    var n = now(a);
    W.wdNavPick.open({anchor: a, label: nameOf(a) + ' 보기', held: held, pick: function(k){ pick(a, +k); },
                      rows: views(a).map(function(v, i){ return {key: String(i), name: v[1], on: i === n}; })});
  }});
  /* 보기가 없는 칸 — 고르개는 없고, 브라우저의 링크 메뉴와 링크 끌기만 막는다 */
  ['contextmenu', 'dragstart'].forEach(function(t){
    D.addEventListener(t, function(e){ if (phone() && e.target.closest && e.target.closest(NAV + ' a')) e.preventDefault(); });
  });

  W.wdNavViews = {bar: bar, seen: seen, press: press, show: show, buzz: buzz, pure: pure};
  function ready(){
    var s = store(), a = D.querySelector(NAV + ' a.on');
    if (shell() || D.body.classList.contains('stage') || !a) return;      /* 칸 문서의 하단 줄은 감춰져 있다 — 껍데기의 줄이 받는다 */
    if (s && s.p === location.pathname && early(s.t, Date.now(), ENTER_MS)) enterAt = Date.now();
    paint();
  }
  if (D.readyState === 'loading') D.addEventListener('DOMContentLoaded', ready); else ready();
})();
