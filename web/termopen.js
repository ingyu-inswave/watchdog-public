/* 터미널과 원격 데스크톱을 여는 길 하나(이슈 #20898, 시안 판단 5·7·8·29·32) — 셸 번들에 들고, 현황 PC 탭의 단추(`[data-term]`)와 검색 창이 함께 쓴다.
     window.wdTermOpen(name, kind, el, rdp)
       리눅스   데스크톱은 PC 마다 하나인 따로 창(`wd-term-<이름>`) — 다시 부르면 그 창이 앞으로 온다. 창이 막혔으면 이 창에서 연다.
                폰은 화면 전체다. 단계 껍데기의 칸(iframe) 안에서 불려도 맨 위 창이 옮겨 가고, 뒤로 한 번이면 보던 화면이다.
       windows  `rdp`(`termhosts.rdp` 의 답)의 링크를 이 기기에 맞는 꼴로 열고 `el` 바로 아래에 안내와 「주소 복사」를 세운다. 링크가 열렸는지는 알 길이 없어
                그렇게 말한다. 관제소 앱은 링크를 안 넘기므로 주소만 복사한다.
       .mine()  이 브라우저가 터미널을 허락받은 기기의 열쇠를 들고 있나(Promise). 관제소에서 끊긴 것은 여기서 모른다 — 터미널 화면이 말한다.
       .app()   관제소 앱 안인가
       .last()  이 브라우저가 마지막으로 연 PC `{n: 이름, p: 연 화면의 길, at: 때}` — 그 뒤로 다른 화면을 열었으면 null(판단 7)
       .moved(주소)  그 주소의 화면을 연다고 알린다
   현황 PC 탭에서는 `t` 도 듣는다 — 마지막에 붙은 PC(`data-last`)의 단추로 포커스가 가고 또 누르면 다음 것이다. 여는 것은 Enter 다. */
(function(W, D){
  'use strict';
  if (W.wdTermOpen) return;
  var PHONE = '(max-width:1179px) and (pointer:coarse)', NOTE_MS = 120000;

  function esc(s){ return String(s).replace(/[&<>"]/g, function(c){ return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]; }); }
  function icon(n){ return '<span class="msr" aria-hidden="true">' + n + '</span>'; }
  function app(){ try { var n = W.top.wdNative; return !!n && n.v === 1; } catch (_) { return false; } }
  function linux(){ var u = navigator.userAgent || ''; return /Linux/.test(u) && !/Android/.test(u); }

  function terminal(name){
    var url = (W.WD_BASE || '') + /*app*/'/term?pc=' + encodeURIComponent(name);
    if (W.matchMedia && W.matchMedia(PHONE).matches){
      var t = W;
      try { if (W.top.location.href) t = W.top; } catch (_) {}          /* 맨 위가 다른 출처면 이 창에서 */
      t.location.assign(url);
      return;
    }
    var at = D.querySelector('[data-popout-size]');
    if (!(W.wdPopout && W.wdPopout.open(url, 'wd-term-' + name, at ? at.getAttribute('data-popout-size') : null))) W.location.assign(url);
  }

  function copied(addr){
    try { return navigator.clipboard.writeText(addr).then(function(){ return true; }, function(){ return false; }); } catch (_) { return Promise.resolve(false); }
  }
  function note(el, name, addr, text, button){
    var box = el.parentNode.querySelector(':scope > .to-note') || el.parentNode.insertBefore(D.createElement('div'), el.nextSibling);
    box.className = 'to-note';
    box.setAttribute('role', 'status');
    box.setAttribute('data-fresh-hold', '');          /* 30초마다 다시 그리는 화면이 이 안내를 걷지 않게. 2분까지다 — 더 붙들면 잰 값이 묵는다 */
    clearTimeout(box._t);
    box._t = setTimeout(function(){ box.removeAttribute('data-fresh-hold'); }, NOTE_MS);
    box.innerHTML = '<p>' + text + '</p>' + (button ? '<button type="button" class="pbtn">' + icon('content_copy') + '<span>주소 복사</span></button>' : '');
    var b = box.querySelector('button');
    if (b) b.addEventListener('click', function(){
      copied(addr).then(function(ok){
        if (!ok) return note(el, name, addr, miss(addr), true);
        b.firstChild.textContent = 'check_circle'; b.lastChild.textContent = '복사했다';
      });
    });
    if (box.scrollIntoView) box.scrollIntoView({block: 'nearest'});
  }
  function miss(addr){ return '<b>' + esc(addr) + '</b> 를 복사하지 못했다. 글을 길게 눌러 고른다.'; }
  function desktop(name, el, rdp){
    if (app()){
      copied(rdp.addr).then(function(ok){
        note(el, name, rdp.addr, ok ? '<b>' + esc(rdp.addr) + '</b> 를 복사했다. 이 기기의 원격 데스크톱 앱에 붙여 넣는다.' : miss(rdp.addr), !ok);
      });
      return;
    }
    try { W.location.href = linux() ? rdp.remmina : rdp.ms; } catch (_) {}          /* 브라우저가 못 읽는 주소여도 안내와 「주소 복사」는 선다 */
    note(el, name, rdp.addr, '<b>' + esc(name) + '</b> 을 열어 달라고 이 기기에 부탁했다. 열렸는지는 관제소가 모른다. 안 뜨면 원격 데스크톱 프로그램(리눅스는 Remmina)에 주소를 직접 넣는다.', true);
  }

  /* ── 마지막에 연 PC(판단 7) ── Ctrl+K 의 첫 줄을 정한다. 다른 화면을 열면 지운다. 브라우저에 하나라 탭과 따로 창이 함께 본다 */
  function slot(){ return 'wd.term.last' + (W.WD_BASE || ''); }      /* 사외 길은 한 출처에 콘솔이 여럿일 수 있다 */
  function last(){ try { var r = JSON.parse(W.localStorage.getItem(slot()) || 'null'); return r && r.n && r.p ? r : null; } catch (_) { return null; } }
  function keep(name){ try { W.localStorage.setItem(slot(), JSON.stringify({n: name, p: W.location.pathname, at: Date.now()})); } catch (_) {} }
  /* 길 → 화면. 이슈 한 건의 면(정보·대화·둘레), 현황의 탭, 이슈 목록의 탭은 한 화면이다(`web/desk.js` 의 `screenOf`) */
  function screenOf(path){
    var b = W.WD_BASE || '', p = b && path.indexOf(b + '/') === 0 ? path.slice(b.length) : path, m = /^\/issues\/\d+(?=\/|$)/.exec(p);
    if (m) return b + m[0];
    if (/^\/infra(\/|$)/.test(p)) return b + /*app*/'/infra';
    return b + (/^\/(issues|skyline|river|map)?$/.test(p) ? /*app*/'/issues' : p);
  }
  function moved(href){
    var r = last();
    if (!r) return;
    try { if (screenOf(new URL(href || W.location.href, W.location.href).pathname) !== screenOf(r.p)) W.localStorage.removeItem(slot()); } catch (_) {}
  }
  /* 이 문서가 사람이 연 화면인가 — 맨 위 창, 셸의 칸, 이슈 창, 알림이 덮는 판(`web/noteover.js`, 누름으로만 열린다). 조수 창처럼 화면 안에 끼운 문서는 아니다. 이슈 창은 목록이 되읽힐 때 저절로 다시 서기도 해
     목록을 사람이 만진 뒤의 것만 친다 */
  function isScreen(){
    try {
      if (W.parent === W || W.__wdDeskAdopted || W.__wdStageAdopted) return true;
      var f = W.frameElement, a = W.parent.navigator.userActivation;
      if (f && f.parentElement && f.parentElement.classList.contains('nover')) return true;
      return !!f && f.classList.contains('iw-frame') && (!a || a.hasBeenActive);
    } catch (_) { return false; }
  }
  /* 스스로 되읽은 문서인가 — 셸의 칸은 `location.replace` 로 되읽어 셸에게 묻는다(`wdDesk.how`·`wdStage.how`) */
  function again(){
    try {
      var P = W.parent, S = P !== W && (P.wdDesk || P.wdStage), h = S && S.how ? S.how(W) : null;
      if (h) return h === 'reload' || h === 'auto';
      return W.performance.getEntriesByType('navigation')[0].type === 'reload';
    } catch (_) { return false; }
  }
  (function(){
    if (!isScreen()) return;
    var fresh = !again(), path = W.location.pathname;
    function shown(){ fresh = false; moved(); }
    if (fresh && !D.hidden) shown();
    /* 가려진 채 실린 문서는 처음 보일 때가 연 때다. 그 뒤로는 셸이 칸을 앞으로 부를 때(스크립트가 쏜 사건)만 — 브라우저 탭을 오가거나 창을 내렸다 올린 것은 연 것이 아니다 */
    D.addEventListener('visibilitychange', function(e){ if (!D.hidden && (fresh || !e.isTrusted)) shown(); });
    W.addEventListener('pageshow', function(e){ if (e.persisted && !D.hidden) shown(); });
    /* 문서를 안 바꾸고 옮기는 화면(이슈 둘레, 앱 대화) */
    if (W.navigation && W.navigation.addEventListener) W.navigation.addEventListener('currententrychange', function(){
      if (W.location.pathname === path) return;
      path = W.location.pathname;
      if (!D.hidden) moved();
    });
  })();

  function open(name, kind, el, rdp){ keep(name); if (kind === 'windows') desktop(name, el, rdp); else terminal(name); }

  /* 기기 열쇠는 `web/termwire.js` 만 안다 — 물을 때 한 번 싣는다 */
  var wire = null;
  function load(){
    return wire = wire || new Promise(function(ok, no){
      if (W.wdTermWire) return ok(W.wdTermWire);
      var s = D.createElement('script');
      s.src = (W.WD_BASE || '') + W.wdTermWireUrl;
      s.onload = function(){ ok(W.wdTermWire); };
      s.onerror = function(){ wire = null; no(new Error('termwire')); };
      D.head.appendChild(s);
    });
  }
  function key(){ return load().then(function(w){ return w.device(); }).then(function(d){ return d ? d.id : ''; }); }
  open.mine = function(){ return key().then(Boolean); };
  open.app = app;
  open.last = last;
  open.moved = moved;
  W.wdTermOpen = open;

  /* ── 현황 PC 탭 ── */
  function tab(){ return D.querySelector('[data-pcs][data-last]'); }
  function buttons(root){
    var see = function(x){ return x.getClientRects().length > 0; }, all = function(s){ return Array.prototype.filter.call(root.querySelectorAll(s), see); };
    return all('.glance [data-t], .pc-card [data-t]').concat(all('.att [data-t]'));
  }

  D.addEventListener('click', function(e){
    var b = e.target && e.target.closest ? e.target.closest('[data-pcs] [data-term]') : null;
    if (!b || e.defaultPrevented || e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    var name = b.getAttribute('data-term'), rdp = b.getAttribute('data-rdp'), kind = rdp ? 'windows' : 'linux';
    if (W._sw && W._sw.opened) W._sw.opened(name, kind);          /* 검색 창의 「최근 연 것」에도 남는다 */
    open(name, kind, b.closest('.att') || b, rdp && JSON.parse(rdp));
  }, true);

  W.addEventListener('keydown', function(e){
    if (e.defaultPrevented || e.isComposing || e.repeat || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey) return;
    /* 검색 창을 한 번 열면 닫힌 시트가 쪽에 남아 층으로 세어진다 — 그것은 뺀다 */
    var root = tab(), K0 = W._kb0, cls = D.body.classList;
    if (!root || !K0 || K0.ch(e) !== 't' || K0.isEdit(e.target) || !D.documentElement.classList.contains('hkon')) return;
    if (cls.contains('hk-g') || cls.contains('hinting') || e.target.closest && e.target.closest('[role=dialog],[aria-modal=true],.sheet') || K0.layered && K0.layered(D.querySelector('#sw-sheet:not(.open)')) || root.querySelector('details.pmenu[open]')) return;
    var bs = buttons(root), i = bs.indexOf(D.activeElement), last = root.getAttribute('data-last');
    var b = i < 0 ? bs.filter(function(x){ return x.getAttribute('data-term') === last; })[0] || bs[0] : bs[(i + 1) % bs.length];
    if (!b) return;
    e.preventDefault(); e.stopImmediatePropagation();
    b.focus({preventScroll: true});
    b.scrollIntoView({block: 'nearest'});
  }, true);

  function paint(){
    var root = tab(), need = root && root.querySelector('[data-need]');
    if (!root) return;
    if (app()) Array.prototype.forEach.call(root.querySelectorAll('[data-rdp] .e'), function(x){ x.textContent = '주소 복사'; });
    /* 안 감춘 채 온 줄은 관제소가 「허락한 기기가 없다」고 안 것이다. 그때 이 브라우저가 들고 있던 열쇠는 끊긴 열쇠라, 그 뒤에 새로 받은 열쇠만 줄을 걷는다 */
    if (need) key().then(function(id){ if (dead === null) dead = need.hidden ? '' : id; need.hidden = !!id && id !== dead; }, function(){ need.hidden = false; });
  }
  var dead = null;
  if (D.readyState === 'loading') D.addEventListener('DOMContentLoaded', paint); else paint();
  /* 따로 창에서 허락받고 돌아왔다. 창이 나란히 떠 있으면 이 쪽은 숨은 적이 없어 포커스로도 본다 */
  D.addEventListener('visibilitychange', function(){ if (!D.hidden) paint(); });
  W.addEventListener('focus', paint);
})(window, document);
