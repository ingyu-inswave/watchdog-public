/* 「내가 할 일」 탭 가로 보기·끌어 옮기기(이슈 #20152 판 1 작업 6, r2 판단 1~40). 판 표식은 mine_view.py 머리 주석.
   - 보기 단추 「세로 · 가로」(`[data-mb-vw]`, mine_view.view_toggle)는 기기에 기억한다(`wd.mine.view` + WD_BASE = 'v'|'h'). 목록 폭이 K.wide
     밑이거나 폰이면 세로이고 「가로」는 `aria-disabled` 에 까닭 툴팁. 가로면 판 뿌리에 `.horiz`(꼴은 web/shell.css grid 영역). 30초 갱신이
     목록을 갈면 flow.js 가 부르는 `_mineApply` 를 이어받아 다시 단다. 데스크톱 처음 한 번 안내(`[data-mb-drag-hint]`)는 「알았다」가
     `wd:mine-drag-hint` 에 '1'.
   - 끌기 시작 — 마우스·펜은 행 어디든(메모 자리·단추·글 칸·고정 손잡이 밖) 누르고 K.start. 손가락은 폰만(r2 판단 15 — 폭 1,180px 넘는
     터치 화면은 끌지 않고 판의 「옮기기」): 밀기 엔진의 길게 누르기(web/swipe.js `detail` 의 `c.lift`, flow.js 가 이 탭에서만 넘긴다)가
     `_mineLift` 를 부르면 든다. 그대로 떼면 시트(`esqSwipe.openRow`), K.slop 넘게 움직이면 끌기. 「최근 끝남」은 들지 않는다.
   - 드는 순간: 판을 닫고, 판 뿌리에 `.dnd`(flow.js busy — 30초 갱신을 미룬다, 목록 아래 여유는 CSS), 든 행은 `.mb-lift` 로 통째로 비우고
     그림자(`.mb-ghost`)가 따라온다(폰은 손가락 K.finger 위). 화면 아래 네 칸(`[data-mb-dock]` — 칸마다 건수, 지금 칸은 「여기 있다」, 꺼진
     칸은 흐림)과 그 위 한 줄(`[data-mb-line]`, aria-live)이 선다. 칸 이름은 그 행의 숨은 「옮기기」 단추 글, 꺼짐·놓기 전 글은 서버가 실은
     `data-mv` 다(규칙은 서버 하나 — 계획이 정한 것 11). 가로에서는 갈래 칸과 「지금 할 것」 구획(`[data-mb-sec]`)에 바로 놓아도 된다.
   - 놓기: 켜진 칸이면 `_mineMove`(web/minememo.js — 하나뿐인 보내기·알림·되돌리기·다시 받기). 꺼진 칸·「여기 있다」는 그대로(알림 없음),
     칸 밖은 「칸 밖에서 놓아 그대로다」, Esc·pointercancel 은 「그만뒀다. 그대로다」(K.note). 든 행은 놓는 순간 제자리로 돌고, 받아진 뒤
     `_mineLanded` 가 옮긴 행이 보이면 K.flash 짚고 안 보이면 알림 끝에 「지금 화면 밖」을 단다. 끈 뒤 따라오는 누름 하나는 먹는다.
     캡처를 잃어 끝이 안 온 끌기는 다음 pointerdown 이 저장 없이 거둔다.
   - 판·시트의 「옮기기」 단추(`[data-mine-to]`, flow_view._move_line)와 키 h·l(keys.js → `_mineSide`, 가로에서만)도 `_mineMove` 다.
   이벤트는 문서 위임만 쓰고 자리는 data 속성으로 찾는다 — 이 파일이 짓는 것(아래 네 칸·그림자)만 제 이름(mb-)을 단다(flow.js 머리 규칙). */
(function(){
  if (window._mineDrag) return;
  window._mineDrag = 1;
  /* 손맛 상수(r2 7절, 판단 36 — 설정이 아니다). 길게 누르기 500ms·그 전 8px 는 밀기 엔진의 `esqSwipe.T.hold`·`T.slop`, 되돌리기 10초는
     알림(`esqSwipe.toast`)의 기본 `T.undo` 그대로라 여기 두지 않는다 */
  var K = {
    start: 4,       /* 마우스·펜 끌기 시작(px) — Windows 끌기 문턱 SM_CXDRAG */
    slop: 8,        /* 폰에서 든 뒤 끌기로 보는 거리(px) — 그 밑에서 떼면 시트 */
    eatMouse: 80,   /* 마우스 끌기 뒤 누름 막기(ms) — 놓을 때 따라오는 누름 하나 */
    eatTouch: 450,  /* 폰 손짓 뒤 누름 막기(ms) — web/sheet.js armSuppress 와 같은 값 */
    finger: 24,     /* 폰 그림자를 손가락 위로 띄우는 높이(px) */
    buzz: 10,       /* 들 때·칸에 들어설 때 진동(ms) */
    note: 4000,     /* 칸 밖 놓기·그만두기 알림(ms) */
    flash: 2000,    /* 놓은 자리 짚기(ms) */
    wide: 900       /* 가로가 서는 목록 폭(px) */
  };
  var PHONE = window.matchMedia('(max-width:1179px) and (pointer:coarse)');      /* flow.js 와 같은 폰 판정 */
  var VIEW_KEY = 'wd.mine.view' + (window.WD_BASE || ''), HINT_KEY = 'wd:mine-drag-hint';
  var NARROW = '창이 좁아 세로로 보인다. 목록 폭 ' + K.wide + 'px 부터 가로';
  var LIFTED = ' 들었다. 놓을 칸 넷', AWAY = '놓을 칸 밖이다. 여기서 떼면 그대로다';
  var OUTSIDE = '칸 밖에서 놓아 그대로다', QUIT = '그만뒀다. 그대로다', OFF_SCREEN = '지금 화면 밖';
  var LANES = {now: 1, wait: 1, todo: 1, decide: 1};                              /* 가로에서 바로 놓는 구획 */
  var NOLIFT = '[data-mb-own],button,input,textarea,select,label,summary,.drag-h';  /* 끌기를 시작하지 않는 자리 */
  var memView = '', D = null, eatTo = 0, quit = null;   /* quit: Esc 로 그만둔 끌기의 {pid, touch} — 그 떼기가 오면 누름을 먹는다 */

  function each(box, sel, f){ Array.prototype.forEach.call(box.querySelectorAll(sel), f); }
  function esc(t){ return String(t).replace(/[&<>"]/g, function(c){ return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]; }); }
  function board(){ return document.querySelector('[data-mine-board]'); }
  function list(){ return document.querySelector('[data-pane=list]'); }
  function rowAt(t){ var r = t && t.closest ? t.closest('[data-mine-iid]') : null, b = board(); return r && b && b.contains(r) ? r : null; }
  function iidOf(r){ return r.getAttribute('data-mine-iid'); }
  function secOf(r){ var s = r.closest('[data-mb-sec]'); return s ? s.getAttribute('data-mb-sec') : ''; }
  function mvOf(r){ try { return JSON.parse(r.getAttribute('data-mv') || 'null'); } catch (e) { return null; } }
  function liftable(r){ return !!r && secOf(r) !== 'done' && !!mvOf(r); }
  function note(text){
    var S = window.esqSwipe, F = window.wdFresh;
    if (S && S.toast) S.toast(text, null, 0, null, K.note);
    else if (F && F.toast) F.toast(text);
  }
  function buzz(){ if (window.esqFeel && window.esqFeel.buzz) window.esqFeel.buzz(K.buzz); }
  function eat(ms){ eatTo = Date.now() + ms; }

  /* ── 보기 ── 저장소가 막히면(사생활 창) 이 쪽 메모리만 산다 */
  function pref(){
    var v = memView;
    try { v = window.localStorage.getItem(VIEW_KEY) || v; } catch (e) { /* 막힌 저장소 */ }
    return v === 'h' ? 'h' : 'v';
  }
  function setPref(v){
    memView = v;
    try { window.localStorage.setItem(VIEW_KEY, v); } catch (e) { /* 막힌 저장소 — 이 쪽에서만 */ }
  }
  function wide(){ var l = list(); return !PHONE.matches && !!l && l.clientWidth >= K.wide; }
  function horiz(){ var b = board(); return !!b && b.classList.contains('horiz'); }
  function paintView(){
    var b = board(), ok = wide(), on = ok && pref() === 'h';
    if (b) b.classList.toggle('horiz', on);
    each(document, '[data-mb-vw]', function(btn){
      var h = btn.getAttribute('data-mb-vw') === 'h';
      btn.setAttribute('aria-pressed', (h ? on : !on) ? 'true' : 'false');
      if (!h) return;
      if (ok) { btn.removeAttribute('aria-disabled'); btn.removeAttribute('title'); btn.removeAttribute('data-tip'); }
      else { btn.setAttribute('aria-disabled', 'true'); btn.setAttribute('title', NARROW); btn.setAttribute('data-tip', NARROW); }
    });
  }
  document.addEventListener('click', function(e){
    var btn = e.target && e.target.closest ? e.target.closest('[data-mb-vw]') : null;
    if (!btn || btn.getAttribute('aria-disabled') === 'true') return;
    setPref(btn.getAttribute('data-mb-vw') === 'h' ? 'h' : 'v');
    paintView();
  });
  var rz = 0;
  function onResize(){ if (!rz) rz = window.requestAnimationFrame(function(){ rz = 0; paintView(); }); }
  window.addEventListener('resize', onResize);
  if (window.ResizeObserver) {                    /* 레일 접기처럼 창은 그대로인데 목록 폭이 바뀌는 때 — 목록은 갈리니 그 부모를 본다 */
    var host = list() && list().parentElement;
    if (host) new window.ResizeObserver(onResize).observe(host);
  }
  PHONE.addEventListener('change', paintView);
  /* 30초 갱신·거르기가 목록을 갈면 flow.js 가 `_mineApply` 를 부른다 — 메모(web/minememo.js) 다음에 보기를 다시 단다 */
  var applyMemo = window._mineApply;
  window._mineApply = function(root){
    if (applyMemo) applyMemo(root);
    paintView();
  };

  /* ── 데스크톱 처음 한 번 안내 ── */
  (function(){
    var h = document.querySelector('[data-mb-drag-hint]'), seen = null;
    if (!h || PHONE.matches) return;
    try { seen = window.localStorage.getItem(HINT_KEY); } catch (e) { seen = null; }
    if (seen === '1') return;
    h.hidden = false;
    var x = h.querySelector('[data-mb-drag-hint-x]');
    if (x) x.addEventListener('click', function(){
      h.hidden = true;
      try { window.localStorage.setItem(HINT_KEY, '1'); } catch (e) { /* 막힌 저장소 — 이 쪽에서만 숨는다 */ }
    });
  })();

  /* ── 들기 ── D = {row, pid, touch, x0, y0, on(들었나), moved(폰 — K.slop 넘게 움직였나), was, mv, over, …} */
  function nameOf(r, k){ var b = r.querySelector('[data-mine-to="' + k + '"]'); return b ? b.textContent.trim() : k; }
  function dockHtml(b, r){
    var mv = D.mv;
    return '<p class="mb-dl" data-mb-line aria-live="polite"></p><div class="mb-dks">' + Object.keys(mv).map(function(k){
      var c = mv[k] || {}, n = b.querySelectorAll('[data-mb-sec="' + k + '"] [data-mine-iid]').length;
      return '<div class="mb-dk' + (c.off ? ' off' : '') + (c.here ? ' here' : '') + '" data-mb-drop="' + esc(k) + '"><b>' + esc(nameOf(r, k))
        + '</b><small>' + (c.here ? '여기 있다' : n + '건') + '</small></div>';
    }).join('') + '</div>';
  }
  function line(text){ var l = document.querySelector('[data-mb-line]'); if (l) l.textContent = text; }
  function lift(x, y){
    var r = D.row, b = board(), P = window._wfPanel, rr = r.getBoundingClientRect(), lr = list().getBoundingClientRect();
    if (P && P.isOpen()) P.close(false);                    /* 누른 일이 판 밑에 가리지 않게(r2 판단 28) */
    D.on = true; D.was = r.getAttribute('data-was'); D.mv = mvOf(r); D.over = null;
    try { var s = window.getSelection && window.getSelection(); if (s) s.removeAllRanges(); } catch (e) { /* 고른 글 없음 */ }
    var dk = document.createElement('div');
    dk.className = 'mb-dock' + (D.touch ? ' mb-dock-ph' : '');
    dk.setAttribute('data-mb-dock', ''); dk.setAttribute('role', 'group'); dk.setAttribute('aria-label', '놓을 칸');
    dk.innerHTML = dockHtml(b, r);
    if (!D.touch) { dk.style.left = Math.round(lr.left) + 'px'; dk.style.width = Math.round(lr.width) + 'px'; }
    var g = document.createElement('div'), t = r.querySelector('[data-lp-t]'), m = r.querySelector('[data-lp-m]');
    var w = Math.round(D.touch ? rr.width - 32 : Math.min(rr.width, 360));
    g.className = 'mb-ghost'; g.setAttribute('aria-hidden', 'true'); g.style.width = w + 'px';
    g.innerHTML = '<span class="mb-gt">' + esc(t ? t.textContent.trim() : '#' + iidOf(r)) + '</span>'
      + (m && m.textContent.trim() ? '<span class="mb-gm">' + esc(m.textContent.trim()) + '</span>' : '');
    b.classList.add('dnd'); r.classList.add('mb-lift');
    document.body.appendChild(dk); document.body.appendChild(g);
    D.dock = dk; D.ghost = g; D.gw = w; D.gh = g.offsetHeight;
    if (D.touch) { D.gx = w / 2; D.gy = D.gh + K.finger; }
    else { D.gx = Math.max(0, Math.min(x - rr.left, w - 24)); D.gy = Math.max(0, Math.min(y - rr.top, D.gh)); }
    place(x, y);
    buzz();
    line('#' + iidOf(r) + LIFTED);
  }
  /* 그림자 — 화면과 아래 칸 밖으로 안 나간다(r2 판단 32) */
  function place(x, y){
    var top = D.dock.getBoundingClientRect().top;
    var l = Math.max(8, Math.min(window.innerWidth - D.gw - 8, x - D.gx)), t = Math.max(8, Math.min(top - D.gh - 8, y - D.gy));
    D.ghost.style.transform = 'translate(' + Math.round(l) + 'px,' + Math.round(t) + 'px)';
  }
  function hit(x, y){
    var el = document.elementFromPoint(x, y), c = el && el.closest ? el.closest('[data-mb-drop]') : null;
    if (c) return c.getAttribute('data-mb-drop');
    if (!horiz()) return null;
    var s = el && el.closest ? el.closest('[data-mb-sec]') : null, b = board(), k = s && b && b.contains(s) ? s.getAttribute('data-mb-sec') : '';
    return LANES[k] && D.mv[k] ? k : null;
  }
  function follow(x, y){
    place(x, y);
    var k = hit(x, y);
    if (k === D.over) return;
    D.over = k;
    var c = k ? D.mv[k] : null, b = board();
    each(document, '[data-mb-drop].over, [data-mb-sec].over', function(x){ x.classList.remove('over'); });
    if (c && !c.off) {
      each(document, '[data-mb-drop="' + k + '"]', function(x){ x.classList.add('over'); });
      if (b) each(b, '[data-mb-sec="' + k + '"]', function(x){ x.classList.add('over'); });
      buzz();
    }
    D.ghost.classList.toggle('on', !!(c && !c.off));
    line(c ? c.preview : AWAY);
  }
  /* 끝 — 그림자·아래 칸·든 자리·.dnd 를 걷는다(D 를 비운다) */
  function end(){
    var d = D;
    D = null;
    if (!d || !d.on) return d;
    each(document, '[data-mine-board].dnd', function(x){ x.classList.remove('dnd'); });
    each(document, '.mb-lift, [data-mb-sec].over', function(x){ x.classList.remove('mb-lift', 'over'); });
    each(document, '[data-mb-dock], .mb-ghost', function(x){ x.remove(); });
    return d;
  }
  function drop(){
    var d = end(), c = d.over ? d.mv[d.over] : null;
    if (!d.row.isConnected) return;                        /* 끄는 사이 목록이 갈렸다 — 본 것과 다른 일을 보내지 않는다 */
    if (!d.over) { note(OUTSIDE); return; }
    if (!c || c.off) return;                               /* 꺼진 칸·「여기 있다」 — 그대로 */
    if (window._mineMove) window._mineMove(iidOf(d.row), d.over, {was: d.was});
  }

  /* 마우스·펜 — 누른 자리를 적고 K.start 를 넘기면 든다. 캡처를 잃은 앞 끌기는 여기서 저장 없이 거둔다 */
  document.addEventListener('pointerdown', function(e){
    quit = null;                                           /* 떼기가 안 온 앞 그만두기 — 새 누름은 먹지 않는다 */
    if (D) end();
    if (PHONE.matches || e.pointerType === 'touch' || e.button || e.isPrimary === false || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    var t = e.target, r = rowAt(t);
    if (!r || (t.closest && t.closest(NOLIFT)) || !liftable(r)) return;
    D = {row: r, pid: e.pointerId, touch: false, x0: e.clientX, y0: e.clientY, on: false};
  }, true);
  document.addEventListener('pointermove', function(e){
    if (!D || e.pointerId !== D.pid) return;
    var far = Math.sqrt(Math.pow(e.clientX - D.x0, 2) + Math.pow(e.clientY - D.y0, 2));
    if (!D.on) {
      if (far < K.start) return;
      if (!D.row.isConnected) { D = null; return; }
      lift(e.clientX, e.clientY);
    } else if (D.touch && !D.moved) {
      if (far < K.slop) return;
      D.moved = true;
    }
    try { var s = window.getSelection && window.getSelection(); if (s && !D.touch) s.removeAllRanges(); } catch (x) { /* 고른 글 없음 */ }
    follow(e.clientX, e.clientY);
  }, true);
  document.addEventListener('pointerup', function(e){
    if (quit && e.pointerId === quit.pid) { eat(quit.touch ? K.eatTouch : K.eatMouse); quit = null; return; }
    if (!D || e.pointerId !== D.pid) return;
    if (!D.on) { D = null; return; }                       /* K.start 안 — 한 번 누름 그대로(판) */
    var d = D;
    eat(d.touch ? K.eatTouch : K.eatMouse);
    if (d.touch && !d.moved) {                             /* 들고 그대로 뗐다 — 1회차처럼 시트 */
      end();
      if (window.esqSwipe && window.esqSwipe.openRow) window.esqSwipe.openRow(d.row);
      return;
    }
    drop();
  }, true);
  /* pointercancel 은 저장이 아니다(reorder.js 의 #149 계약) */
  function cancel(e){ if (quit && e.pointerId === quit.pid) quit = null; if (!D || e.pointerId !== D.pid) return; if (end().on) note(QUIT); }
  document.addEventListener('pointercancel', cancel, true);
  /* Esc 뒤 따라오는 떼기의 누름 하나도 먹는다(위 pointerup) — 안 먹으면 그 누름이 행 링크로 판을 연다 */
  window.addEventListener('keydown', function(e){
    if (!D || !D.on || e.key !== 'Escape' || e.defaultPrevented) return;   /* 앞 층이 받은 Esc 는 비킨다(이슈 #20292 L1) */
    e.preventDefault(); e.stopPropagation();
    quit = {pid: D.pid, touch: D.touch};
    end();
    note(QUIT);
  }, true);
  /* 끈 뒤 따라오는 누름 하나 — 판을 열거나 행 링크로 들어가지 않게 */
  window.addEventListener('click', function(e){
    if (Date.now() >= eatTo) return;
    eatTo = 0;
    e.preventDefault(); e.stopPropagation();
  }, true);
  /* 행 본문은 링크라 브라우저 끌어 놓기가 손짓을 가져간다(pointercancel) — 판 안 행에서는 막는다 */
  document.addEventListener('dragstart', function(e){ if (rowAt(e.target)) e.preventDefault(); });
  /* 폰 — 든 손가락의 움직임은 쪽을 굴리지 않는다. 처리기는 막을 수 있어야 해서 passive 가 아니다(들지 않은 손짓은 바로 돌려보낸다) */
  document.addEventListener('touchmove', function(e){ if (D && D.touch && D.on && e.cancelable) e.preventDefault(); }, {passive: false});

  /* 폰 길게 누르기(web/swipe.js `detail` 의 `c.lift`) — 들었으면 true(엔진은 시트를 열지 않는다) */
  window._mineLift = function(r, pid, x, y){
    if (D || !PHONE.matches || !liftable(r) || !rowAt(r)) return false;
    D = {row: r, pid: pid, touch: true, x0: x, y0: y, on: false, moved: false};
    lift(x, y);
    /* 셸의 당겨서 새로고침(web/sheet.js)은 같은 누름을 당기기 대기로 쥐고 있다 — 터치 취소로 걷는다(그 처리기는 사건 칸을 읽지 않는다) */
    try { document.dispatchEvent(new Event('touchcancel')); } catch (x2) { /* 옛 브라우저 */ }
    return true;
  };

  /* 받아진 뒤(web/minememo.js `_mineMove`) — 옮긴 행이 목록 칸 안에 보이면 K.flash 짚고, 안 보이면 알림 끝에 「지금 화면 밖」(다른 구획이면
     「「그 구획」에 섰다, 지금 화면 밖」, r2 판단 38). 굴리지 않는다 */
  window._mineLanded = function(iid, to, resay){
    var b = board(), r = b && b.querySelector('[data-mine-iid="' + String(iid).replace(/\D/g, '') + '"]'), l = list();
    if (!r || !l) return;
    var rr = r.getBoundingClientRect(), lr = l.getBoundingClientRect();
    var top = Math.max(0, lr.top), bottom = Math.min(window.innerHeight, lr.bottom);
    if (rr.height && rr.bottom > top && rr.top < bottom) {
      r.classList.add('mb-hit');
      setTimeout(function(){ r.classList.remove('mb-hit'); }, K.flash);
      return;
    }
    var s = r.closest('[data-mb-sec]'), k = s ? s.getAttribute('data-mb-sec') : '', name = s ? s.getAttribute('aria-label') : '';
    resay(' — ' + (k && k !== to && name ? '「' + name + '」에 섰다, ' : '') + OFF_SCREEN);
  };

  /* 가로 보기의 h·l(keys.js) — 고른 행을 옆 칸으로. 칸 차례는 서버가 실은 `data-mv` 의 차례(지금 할 것 · 기다리는 것 · 할 일 · 정할 것),
     지금 칸은 행이 선 구획(14일 안 기한이면 그 갈래). 가로가 아니면 false(키를 막지 않는다), 끝이거나 꺼진 칸이면 아무 일 없이 true */
  window._mineSide = function(r, dir){
    if (!horiz() || !rowAt(r)) return false;
    var mv = mvOf(r), s = secOf(r);
    if (!mv || s === 'done') return false;
    var ks = Object.keys(mv), cur = LANES[s] ? s : r.getAttribute('data-gal'), to = ks[ks.indexOf(cur) + dir];
    if (to && mv[to] && !mv[to].off && window._mineMove) window._mineMove(iidOf(r), to);
    return true;
  };

  /* 판·시트의 「옮기기」 단추 — 지금 칸(눌린 것)은 그대로. 시트의 복제 단추는 엔진이 막고(preventDefault) 행의 원래 단추를 눌러 준다 */
  document.addEventListener('click', function(e){
    var btn = e.target && e.target.closest ? e.target.closest('[data-mine-to]') : null;
    if (!btn || e.defaultPrevented || btn.disabled || btn.closest('.sheet')) return;
    e.preventDefault();
    if (btn.getAttribute('aria-pressed') === 'true' || !window._mineMove) return;
    window._mineMove(btn.getAttribute('data-iid'), btn.getAttribute('data-mine-to'), {was: btn.getAttribute('data-was')});
  });

  paintView();
})();
