/* 저녁 한 장(이슈 #20794) — `/decisions?f=revert` 「세션이 정한 것」의 판, 뒤집기, 본 것. `decisions.render_page` 가 이 보기에만 인라인으로 싣는다.
   마크업은 `settled_page.py`, 배치와 손맛 값은 시안 `specs/2026-12-29-settle-20794-mockups/decisions.md` 2절 A·5절이 정본이다.

   - 판의 글은 서버가 행마다 `<template>` 으로 함께 실었다. 1000px 이상은 오른쪽 판(`[data-ev-pane]`)에 늘 하나를 세우고, 그 아래는 포인터와 상관없이
     셸의 아래 시트(web/sheet.js `esqSheet`)에 싣는다. 좁은 마우스 창은 셸이 시트 꼴을 안 그려 `html.evs` 아래 web/settled.css 가 받는다.
   - 다른 보기를 한 번 누르면 뿌리의 `data-grace` 초 뒤에 `data-flip` 으로 나간다. 남은 유예는 화면이 아니라 여기(`S`, 열쇠는 `data-row`)가 들어서,
     목록이 뿌리째 갈려도(web/fresh.js) 새 행에 다시 그려지고 한 번만 나간다. 나갈 주소와 값도 함께 들어 그 행이 사라져도 나간다.
     화면이 가려지거나 떠나면 남은 것을 그 자리에서 `sendBeacon` 으로 낸다.
   - 서버가 답하면 그 날의 장을 다시 받아 달라진 행만 갈아 끼운다 — 뒤집으면 같은 이슈의 다른 행도 받는 곳이 바뀐다. 못 전했거나 받아졌는지 모르는
     표(`S`)는 그 장의 행에 견줘(`judge`) 정한다. 서버가 안 든 것을 든 것처럼 그리지 않고, 사람이 마지막에 고른 것을 말없이 버리지 않는다.
   - 주소의 `row=` 가 가리킨 줄(뿌리의 `data-open-row`)은 처음 한 번만 연다 — 접힌 묶음이면 묶음도 편다. 연 뒤에는 주소의 `row=` 를
     `keep=` 으로 바꾼다 — 다시 읽거나 뒤로 오면 판은 안 열고 목록에 서며, 저장소 밖의 줄도 남는다(서버가 `keep` 으로 세운다). 내가 한 말(`.ev-tx`)은 그린 뒤 재서 넘칠 때만 「다 보기」를 세운다(`clip`).
   - 본 것은 펴진 묶음의 행이 화면에 든 때 모아서 `data-seen` 에 한 번씩 알린다.

   S 의 `k`                              그리는 보기      그 날의 새 장을 받으면(답이 온 뒤에 청한 장만 믿는다)
   grace 유예                            사람이 고른 것   그대로. 앞의 표(`prev`)만 견준다
   send  보내는 중                       사람이 고른 것   답을 기다린다. 「이미 그 보기다」(409)를 받았으면(`no`) 고른 것이 보이면 지우고 아니면 fail
   away  떠나며 냄 — 받아졌는지 모른다   사람이 고른 것   보이면 지운다. WAIT 이 지나면 fail, 아니면 다시 본다
   done  받아졌으나 새 행을 못 받음      사람이 고른 것   지운다
   fail  못 전함                         서버의 것        보이면 지운다. 끊긴 것(`maybe`)은 WAIT 까지 다시 본다
   그 장에 행이 없으면 다음 날의 장을 한 번 더 본다(`moved`) — 저녁 알림 뒤에 정한 것은 자정까지만 오늘 장에 있고 그 뒤로는 다음 날 장에 선다. 거기에도 없으면
   away 는 fail, done 은 지운다 */
(function(){
  'use strict';
  if (window._wdSettled || !document.querySelector('[data-ev]')) return;
  window._wdSettled = 1;
  var W = window, D = document, H = D.documentElement;
  var WIDE = W.matchMedia('(min-width:1000px)');
  var WAIT = 60000;                              /* 답을 이만큼 기다리고, 받아졌는지 모르는 것을 이만큼 본다 — 서버가 잠금을 기다리는 한도(`settleflip.WAIT_SEC` 40초)보다 길게 */
  var S = {}, cur = '', allOf = '', sheetOn = false, top0 = 0, notes = {}, tick = 0, ate = 0, clock = 0;
  H.classList.add('evs');

  function root(){ return D.querySelector('[data-ev]'); }
  function at(name){ var r = root(); return r && r.getAttribute('data-' + name) || ''; }
  function list(){ return D.querySelector('[data-ev-list]'); }
  function side(){ return D.querySelector('[data-ev-pane]'); }
  function each(l, f){ Array.prototype.forEach.call(l || [], f); }
  function esc(s){ return String(s == null ? '' : s).replace(/[&<>"]/g, function(c){ return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]; }); }
  function ic(n){ return '<span class="msr" aria-hidden="true">' + n + '</span>'; }
  function row(key){ return key ? D.querySelector('.ev-row[data-row="' + key + '"]') : null; }
  function keyOf(li){ return li.getAttribute('data-row'); }
  function num(li, name){ return +li.getAttribute('data-' + name) || 0; }
  function norm(t){ return String(t || '').replace(/\r\n?/g, '\n').trim(); }
  function said(li){ return norm(li.getAttribute('data-text')); }
  function tpl(li){ return li.querySelector('template'); }
  /* 접힌 묶음 안의 행은 좌표가 살아 있어 checkVisibility 로 잰다(web/kbdbase.js `shown` 과 같다) */
  function drawn(li){ return li.getClientRects().length > 0 && (!li.checkVisibility || li.checkVisibility()); }
  function shown(){ return Array.prototype.filter.call(D.querySelectorAll('.ev-row'), drawn); }
  function pan(){ return WIDE.matches ? D.querySelector('[data-ev-pane] .ev-pan') : sheetOn ? D.querySelector('.sheet .ev-pan') : null; }
  /* 유예 중인 것 — 고른 차례대로. 열쇠가 숫자 꼴이라 Object.keys 의 차례는 결정 번호다 */
  function graced(){ return Object.keys(S).filter(function(k){ return S[k].k === 'grace'; }).sort(function(a, b){ return S[a].at - S[b].at; }); }
  function moving(s){ return !!s && (s.k === 'grace' || s.k === 'send' || s.k === 'away'); }
  function K(){ return W.esqFeel ? W.esqFeel.K : {swipe: 0.5, flingV: 120, flingMin: 60, slop: 8, edge: 20, eat: 450}; }

  /* ── 쓰던 글 — 행을 옮겨도, 화면을 나갔다 와도 남는다(web/keep.js) ── */
  function note(key){ var X = W.wdKeep, d = X && X.get('flip:' + key); return d ? String(d.v) : notes[key] || ''; }
  function noteSet(key, v){
    var X = W.wdKeep, ok = false;
    if (v) { notes[key] = v; if (X) ok = X.set('flip:' + key, v); }
    else { delete notes[key]; if (X) X.del('flip:' + key); ok = true; }
    return ok;
  }

  /* ── 그리기 ── */
  function left(s){ return Math.max(0, Math.ceil((s.end - Date.now()) / 1000)); }
  /* 행과 판이 그릴 표 — 못 전한 것은 서버의 장을 다시 본 뒤로는 서버의 보기를 그리고, 사람이 고른 것은 끝자리 글이 말한다 */
  function over(s){ return s && !(s.k === 'fail' && s.known) ? s : null; }
  function lostName(s, li){ return !li || over(s) || landed(s, li) ? '' : s.opt ? '「' + esc(head(li, s.opt)) + '」 ' : '글로 적은 것을 '; }
  function stat(key, brief){
    var s = S[key];
    if (s.k === 'grace') return '<span class="ev-stt ev-wait">' + ic('hourglass_top') + (brief ? '' : '뒤집는 중 ') + '<span class="num" aria-hidden="true" data-ev-left="' + key + '">' + left(s) + '초</span></span>';
    if (s.k === 'fail') return '<span class="ev-stt ev-bad">' + ic('warning') + (brief ? '전하지 못함' : '<span>' + lostName(s, row(key)) + '전하지 못함' + (s.why ? '<br><span class="ev-mut">' + esc(s.why) + '</span>' : '') + '</span>') + '</span>';
    if (s.k === 'done') return '<span class="ev-stt ev-ok">' + ic('check_circle') + esc(brief ? '뒤집음' : s.why || '뒤집음') + '</span>';
    return '<span class="ev-stt ev-wait">' + ic('hourglass_top') + '보내는 중</span>';
  }
  function head(li, n){
    var b = tpl(li).content.querySelector('.ev-opt[data-opt="' + n + '"] .ev-h');
    return b ? b.textContent : '';
  }
  function again(key, word){ return '<button type="button" class="' + word + '" data-ev-again="' + key + '">' + (word === 'btn' ? ic('replay') : '') + '다시 보내기</button>'; }
  /* 행 — 고른 보기의 글과 끝자리만 바꾼다. 서버가 그린 처음 글은 `_ev` 에 들고 되돌릴 때 쓴다 */
  function paintRow(li){
    var key = keyOf(li), s = S[key], o = over(s), pk = li.querySelector('.ev-pick .ev-el'), rs = li.querySelector('.ev-rs'), st = li.getAttribute('data-state'), h;
    if (!li._ev) li._ev = {pick: pk.textContent, rs: rs ? rs.innerHTML : ''};
    pk.textContent = !o ? li._ev.pick : o.opt ? li.hasAttribute('data-how') && o.opt === num(li, 'first') ? li.getAttribute('data-how') : head(li, o.opt) : '글로 적음 — ' + o.text;
    h = s ? stat(key, true) + (s.k === 'grace' ? '<button type="button" class="ev-lnk" data-ev-undo="' + key + '">되돌리기</button>' : s.k === 'fail' ? again(key, 'ev-lnk') : '')
      : li._ev.rs + (st === 'failed' ? again(key, 'ev-lnk') : '');
    if (h && !rs) { rs = D.createElement('div'); rs.className = 'ev-rs'; li.querySelector('.ev-rm').insertAdjacentElement('afterend', rs); }
    if (rs) { if (h) { if (rs.innerHTML !== h) rs.innerHTML = h; } else rs.remove(); }
    if (s || st) li.setAttribute('data-st', s ? s.k : 'sent'); else li.removeAttribute('data-st');
  }
  /* 판 — 보기의 고른 표시와 아래 줄. 요소를 갈지 않고 고쳐 초점과 쓰던 글이 남는다 */
  function dress(p, li){
    var key = keyOf(li), s = S[key], o = over(s), first = num(li, 'first'), pick = o ? o.opt : num(li, 'pick'), shut = moving(s) && s.k !== 'grace', ta = p.querySelector('.ev-note textarea'), v, foot = p.querySelector('.ev-pf');
    each(p.querySelectorAll('.ev-opt,[data-textflip]'), function(b){ if (shut) b.setAttribute('aria-disabled', 'true'); else b.removeAttribute('aria-disabled'); });      /* 보내는 동안에는 새로 고르지 못한다 */
    each(p.querySelectorAll('.ev-opt'), function(b){
      var n = +b.getAttribute('data-opt'), on = n === pick, was = b.getAttribute('aria-pressed') === 'true';
      b.querySelector('.ev-act').textContent = on ? (n === first ? li.hasAttribute('data-how') ? '지금' : '세션이 정함' : o && o.k !== 'done' ? '고름' : '뒤집음') : n === first ? '되뒤집기' : '뒤집기';
      if (on === was) return;
      b.classList.toggle('ev-on', on); b.classList.toggle('ev-can', !on);
      b.setAttribute('aria-pressed', on ? 'true' : 'false');
      b.firstElementChild.outerHTML = on ? ic('check') : '<span class="ev-k num" aria-hidden="true">' + n + '</span>';
    });
    if (ta && !p._note) {
      p._note = 1;
      v = note(key);
      if (v && norm(v) === said(li)) { noteSet(key, ''); v = ''; }
      if (v) { ta.value = v; ta.closest('details').open = true; }
      if (W.wdKeep) W.wdKeep.own(p, true);
    }
    clip(p, key);
    if (p._foot === undefined) p._foot = foot.innerHTML;
    var had = foot.contains(D.activeElement), h, close = WIDE.matches ? '' : '<button type="button" class="btn" data-ev-close>닫기</button>';
    if (s && s.k === 'grace') h = stat(key) + '<button type="button" class="btn" data-ev-undo="' + key + '">되돌리기</button><button type="button" class="btn ev-pri" data-ev-now="' + key + '">지금 보내기</button>';
    else if (s) h = stat(key) + (s.k === 'fail' ? again(key, 'btn') : '') + close;
    else if (p._foot) h = p._foot + (li.getAttribute('data-state') === 'failed' ? again(key, 'btn') : '') + close;
    else if (WIDE.matches) h = H.classList.contains('hkon') ? hints(li, p) : '';
    else h = steps(li) + '<span class="ev-sp"></span>' + close;
    var sign = s && s.k === 'grace' ? 'grace' + s.at : h;                    /* 남은 초만 다른 것은 다시 쓰지 않는다 — 읽어 주는 줄이라 초마다 읽힌다 */
    if (foot._h !== sign) { foot._h = sign; foot.innerHTML = h; }
    foot.hidden = !h;
    if (had && !foot.contains(D.activeElement)) home(li);
  }
  /* 넉 줄에서 접은 내 말 — 넘친 것에만 「다 보기」를 세운다. 편 것은 그 판이 다시 그려져도 편 채다. 폭이 바뀌면 다시 잰다 */
  function clip(p, key){
    each(p.querySelectorAll('.ev-said'), function(box){
      var t = box.querySelector('.ev-tx'), b = box.querySelector('[data-ev-all]'), all = allOf === key;
      if (all && !t.classList.contains('ev-cut')) return;      /* 이미 편 글은 접어 재지 않는다 — 접는 순간 판이 짧아져 굴린 자리를 잃는다 */
      t.classList.add('ev-cut');
      b.hidden = t.scrollHeight <= t.clientHeight + 1;
      if (all) t.classList.remove('ev-cut');
      b.setAttribute('aria-expanded', all ? 'true' : 'false');
      b.textContent = all ? '줄이기' : '다 보기';
    });
  }
  function hints(li, p){
    var kb = function(k, w){ return '<span>' + k + ' ' + w + '</span>'; }, n = p.querySelectorAll('.ev-opt').length;
    return '<p class="ev-keys">' + (n ? kb('<kbd>1</kbd> – <kbd>' + Math.min(n, 9) + '</kbd>', '뒤집기') : '') + kb('<kbd>j</kbd> <kbd>k</kbd>', '옮기기')
      + (n ? kb('<kbd>r</kbd>', '글로 적기') : '') + (p.querySelector('form.rev') ? kb('<kbd>u</kbd>', '다시 묻게 하기') : '') + '</p>';
  }
  function steps(li){
    var L = shown(), i = L.indexOf(li);
    function b(d, name, icon, on){ return '<button type="button" class="ev-ib" data-ev-step="' + d + '" aria-label="' + name + '" title="' + name + '"' + (on ? '' : ' disabled') + '>' + ic(icon) + '</button>'; }
    return b(-1, '이전 결정', 'navigate_before', i > 0) + '<span class="num ev-mut">' + (i + 1) + ' / ' + L.length + '</span>' + b(1, '다음 결정', 'navigate_next', i >= 0 && i < L.length - 1);
  }
  /* 누른 단추가 사라진 뒤의 초점 — 넓은 화면은 그 행, 시트는 판 제목 */
  function home(li){
    var to = WIDE.matches ? li.querySelector('.ev-rm') : D.querySelector('.sheet .ev-pan h2');
    if (to) to.focus({preventScroll: true});
  }
  function paint(key){
    var li = row(key), p = pan();
    if (li) paintRow(li);
    if (li && p && key === cur) dress(p, li);
    var r = root(), busy = Object.keys(S).some(function(k){ return moving(S[k]); });
    if (r) { if (busy) r.setAttribute('data-fresh-hold', ''); else r.removeAttribute('data-fresh-hold'); }
    if (graced().length) { if (!tick) tick = setInterval(count, 200); } else { clearInterval(tick); tick = 0; }
  }
  function count(){
    graced().forEach(function(k){
      var s = S[k], t = left(s) + '초';
      if (Date.now() >= s.end) { send(k); return; }
      each(D.querySelectorAll('[data-ev-left="' + k + '"]'), function(e){ if (e.textContent !== t) e.textContent = t; });
    });
  }

  /* ── 판을 세우기 ── */
  function mark(){
    each(D.querySelectorAll('.ev-row'), function(li){
      var on = WIDE.matches && keyOf(li) === cur, b = li.querySelector('.ev-rm');
      if (on === li.hasAttribute('data-open')) return;
      if (on) { li.setAttribute('data-open', ''); b.setAttribute('aria-current', 'true'); } else { li.removeAttribute('data-open'); b.removeAttribute('aria-current'); }
      b.classList.toggle('sel', on);
    });
  }
  function fill(li){
    var a = side(), keep = a._key === keyOf(li) ? a.querySelector('.ev-pan') && a.scrollTop : 0;
    a.textContent = ''; a.appendChild(D.importNode(tpl(li).content, true)); a._key = keyOf(li);
    a.classList.remove('ev-none');
    dress(a.querySelector('.ev-pan'), li);
    a.scrollTop = keep || 0;
  }
  function show(key){
    var li = row(key);
    if (!li) return;
    if (WIDE.matches) { if (cur === key && side()._key === key) return; cur = key; mark(); fill(li); return; }
    var X = W.esqSheet;
    if (!X) return;
    cur = key;
    sheetOn = true;
    X.open(tpl(li).innerHTML, {label: '정한 것 하나', pull: true, from: li.querySelector('.ev-rm'), onClose: function(how){
      sheetOn = false;
      var b = row(cur) && row(cur).querySelector('.ev-rm');
      if (how === 'menu' || !b || WIDE.matches) return;
      b.focus({preventScroll: true}); b.scrollIntoView({block: 'nearest'});
    }});
    sheet(li, 0);
  }
  function sheet(li, dir){
    var p = D.querySelector('.sheet .ev-pan'), b = p.querySelector('.ev-pb');
    dress(p, li);
    if (dir) { b.style.setProperty('--ev-from', dir * 24 + 'px'); b.classList.add('ev-turn'); }
    swipe(p, b);
    setTimeout(function(){ var h = p.isConnected && p.querySelector('h2'); if (h) h.focus({preventScroll: true}); }, 0);
  }
  function step(d){
    var L = shown(), i = L.indexOf(row(cur)), li = i < 0 ? null : L[i + d];
    if (!li || !sheetOn) return false;
    cur = keyOf(li);
    W.esqSheet.swap(tpl(li).innerHTML);
    sheet(li, d);
    return true;
  }
  /* 넓은 화면의 판은 늘 보이는 행 하나를 든다 — 거르거나 접어 그 행이 사라지면 첫 행으로 */
  function seat(){
    if (!WIDE.matches || !side()) return;
    var L = shown(), li = row(cur);
    if (!li || L.indexOf(li) < 0) li = L[0];
    if (!li) { cur = ''; side()._key = ''; side().textContent = ''; side().classList.add('ev-none'); return; }
    show(keyOf(li));
  }
  function measure(){
    var t = D.querySelector('.ev-two');
    if (t && WIDE.matches) t.style.setProperty('--ev-top', Math.round(t.getBoundingClientRect().top + W.scrollY) + 'px');
  }

  /* ── 시트 안 좌우 넘기기 — 값은 시안 5절(공용 상수 `esqFeel.K`). 손잡이로 닫기와 뒤로는 시트의 것이다 ── */
  function swipe(p, b){
    var g = null, F = W.esqFeel;
    if (!F) return;
    p.addEventListener('pointerdown', function(e){
      if (e.pointerType === 'mouse' || e.isPrimary === false || e.clientX < K().edge || e.target.closest('textarea')) return;
      g = {id: e.pointerId, x: e.clientX, y: e.clientY, on: false, d: 0, pts: [[e.timeStamp, e.clientX]]};
    });
    p.addEventListener('pointermove', function(e){
      if (!g || e.pointerId !== g.id) return;
      var dx = e.clientX - g.x, dy = e.clientY - g.y;
      if (!g.on) {
        if (Math.max(Math.abs(dx), Math.abs(dy)) < K().slop) return;
        if (Math.abs(dx) <= Math.abs(dy)) { g = null; return; }
        g.on = true; b.classList.remove('ev-turn');
        try { p.setPointerCapture(g.id); } catch (x) {}
      }
      e.stopPropagation();                       /* 가로로 정해진 손가락은 시트가 닫기로 읽지 않는다 */
      g.pts.push([e.timeStamp, e.clientX]);
      g.pts = g.pts.filter(function(q){ return e.timeStamp - q[0] <= 100; });
      g.d = dx; F.follow(b, 'x').set(dx);
    });
    /* 놓거나 빼앗긴 이 손가락의 가로 끌기 — 없으면 null. `v` 는 마지막 0.1초의 속도 */
    function lift(e){
      if (!g || e.pointerId !== g.id) return null;
      var q = g, a = q.pts[0], z = q.pts[q.pts.length - 1];
      g = null;
      if (!q.on) return null;
      ate = Date.now();
      q.v = z[0] > a[0] ? (z[1] - a[1]) / (z[0] - a[0]) * 1000 : 0;
      return q;
    }
    function spring(q){ F.follow(b, 'x').to(0, {velocity: q.v}).then(function(ok){ if (ok) b.style.transform = ''; }); }
    function end(e){
      var q = lift(e);
      if (!q) return;
      var far = Math.abs(q.d) > p.offsetWidth * K().swipe, flung = Math.abs(q.d) >= K().flingMin && q.v * q.d > 0 && Math.abs(q.v) >= K().flingV;
      if ((far || flung) && step(q.d < 0 ? 1 : -1)) { F.buzz(6); return; }
      spring(q);
    }
    /* 브라우저가 가져간 손가락(`pointercancel`)은 손을 뗀 것이 아니다 — 넘기지 않고 제자리로만 돌린다(이슈 #149 의 꼴) */
    function cancel(e){ var q = lift(e); if (q) spring(q); }
    p.addEventListener('pointerup', end); p.addEventListener('pointercancel', cancel);
  }

  /* ── 뒤집기 ── */
  function entry(li, opt, text){
    return {k: 'grace', opt: opt, text: norm(text), first: num(li, 'first'), url: li.getAttribute('data-flip'), q: li.getAttribute('data-q') || '0', token: at('token'),
            iid: (li.getAttribute('data-addr') || '').split('.')[0], day: at('day')};
  }
  function flip(key, opt, text){
    var li = row(key), s = S[key], base = s && s.k === 'grace' ? s.prev : s, nu;
    if (!li || !li.hasAttribute('data-flip') || (base && moving(base))) return;
    nu = entry(li, opt, text);
    /* 이미 그 보기면 보낼 것이 없다. 앞의 것이 받아졌는지 모르면(`base`) 화면의 보기를 믿지 않고 보낸다 — 서버가 다른 보기를 들었을 수 있다 */
    if (!base && landed(nu, li)) { if (s) undo(key); return; }
    if (s && s.k === 'grace' && opt && s.opt === opt) return;
    nu.at = ++clock; nu.end = Date.now() + (+at('grace') || 10) * 1000; nu.prev = base || null;
    S[key] = nu;
    if (W.esqFeel) W.esqFeel.buzz();
    paint(key);
  }
  function undo(key){
    var s = S[key];
    if (!s || s.k !== 'grace') return;
    if (s.prev) S[key] = s.prev; else delete S[key];
    paint(key);
  }
  function bodyOf(s){
    var f = new URLSearchParams({token: s.token, q: s.q});
    if (s.opt) f.set('opt', s.opt); else f.set('text', s.text);
    return f;
  }
  /* 낸 것의 답이 왔거나(또는 답을 못 받게 됐거나) — 이 뒤에 청한 장만 이 표를 정한다 */
  function got(s){ s.got = ++clock; s.t0 = Date.now(); s.known = s.maybe = s.moved = 0; }
  var ready = [];                                                          /* 답이 온 쓰기의 표(`wdFresh.mine`) — 그 뒤에 청한 장으로 돌려준다 */
  function send(key){
    var s = S[key], F = W.wdFresh, tk = null, C = W.AbortController ? new AbortController() : null, lim;
    if (!s || (s.k !== 'grace' && s.k !== 'fail')) return;
    s.k = 'send'; s.prev = null; s.why = s.no = ''; s.known = 0;
    if (F && F.mine) try { tk = F.mine([s.iid]); } catch (x) {}
    paint(key);
    lim = C && setTimeout(function(){ C.abort(); }, WAIT);                   /* 멈춘 요청은 끊긴 것으로 친다 — 서버는 받았을 수 있다 */
    fetch(s.url, {method: 'POST', body: bodyOf(s), credentials: 'same-origin', signal: C ? C.signal : undefined, keepalive: s.text.length < 15000, headers: {'Accept': 'application/json'}}).then(function(r){
      return r.json().then(function(j){
        if (r.ok && j.state && j.state !== 'failed') return j;
        throw j.error || j.state ? {said: r.status, why: j.error || j.text || '서버가 받지 않았다(' + r.status + ')'} : {};
      });
    }).then(function(j){
      got(s);
      s.k = 'done'; s.why = j.text || '';
      if (s.text && norm(note(key)) === s.text) noteSet(key, '');
    }, function(x){
      /* 우리 서버가 한 말(`said`)만 거절이다. 끊은 것(AbortError 도 `code` 가 있다), 망 오류, 잘린 본문은 끊긴 연결이라 받아졌는지 더 본다 */
      var code = x && x.said || 0, why = code ? x.why : '연결이 끊겼다';
      got(s);
      if (code === 409 && s.opt && s.opt === s.first) { s.no = why; return; }      /* 「이미 그 보기로 정했다」일 수 있다 — 서버의 행을 보고 정한다 */
      s.k = 'fail'; s.why = why; s.maybe = !code || code >= 500 ? 1 : 0;
    }).then(function(){
      clearTimeout(lim);
      if (tk) ready.push(tk);
      paint(key);
      load(s.day);
    });
  }
  /* 서버가 못 전했다고 적은 행 — 같은 값을 다시 보낸다(서버는 같은 뒤집기를 두 번 세지 않는다) */
  function resend(key){
    var li = row(key);
    if (!S[key] && li) { S[key] = entry(li, num(li, 'pick'), said(li)); S[key].k = 'fail'; }
    send(key);
  }
  /* 화면이 가려지거나 떠난다 — 유예 중인 것을 지금 낸다. `k` 를 먼저 바꿔 두 사건이 잇달아 와도 한 번만 나간다 */
  function leave(){
    graced().forEach(function(key){
      var s = S[key], b = bodyOf(s), ok = false;
      s.k = 'away'; s.prev = null; got(s);
      try { ok = !!navigator.sendBeacon && navigator.sendBeacon(s.url, b); } catch (x) { ok = false; }
      if (!ok) try { fetch(s.url, {method: 'POST', body: b, credentials: 'same-origin', keepalive: true, headers: {'Accept': 'application/json'}}).catch(function(){}); } catch (x) {}
      paint(key);
    });
    tell(true);
  }
  /* 받아졌는지 아직 모르는 것 */
  function owed(s){ return s.k === 'away' || s.k === 'done' && Date.now() - s.t0 < WAIT || s.k === 'send' && !!s.no || s.k === 'fail' && (!!s.maybe || s.moved === 1 && Date.now() - s.t0 < WAIT); }
  function sent(s){ return s && s.k === 'grace' && s.prev || s; }           /* 유예 중이면 그 앞에 낸 것 */
  function owing(){ return Object.keys(S).map(function(k){ return sent(S[k]); }).filter(owed); }
  function after(day){ return new Date(Date.parse(day + 'T00:00:00Z') + 864e5).toISOString().slice(0, 10); }
  function look(){ owing().forEach(function(s){ load(s.day); }); }
  /* 돌아왔다 — 오래 가려졌던 폰은 망이 늦게 붙는다. 한도가 이미 지났어도 20초는 더 보고 말한다 */
  function back(){
    var l = owing();
    l.forEach(function(s){ s.t0 = Math.max(s.t0, Date.now() - WAIT + 20000); });
    if (l.length) setTimeout(look, 400);
  }

  /* ── 서버의 새 행 ── */
  function landed(s, li){ return s.opt ? num(li, 'pick') === s.opt : !num(li, 'pick') && said(li) === s.text; }
  /* 표 하나를 서버의 행에 견준다 → 남길 표, 행이 다 말하면 null. nu: 그 장의 행(장에 없으면 null, 장을 못 받았으면 undefined).
     t: 그 장을 청한 때(`clock`, 모르면 null) — 답보다 먼저 청한 장에는 아직 안 실렸을 수 있어, 언제 청했는지 모르는 장은 고른 것이 보일 때만 믿는다 */
  function judge(s, nu, t){
    if (!s) return null;
    if (s.k === 'grace') { s.prev = judge(s.prev, nu, t); return s; }
    if (s.k === 'send' && !s.no) return s;
    var fresh = nu !== undefined && t > (s.got || 0), late = Date.now() - s.t0 >= WAIT;
    if (nu && (fresh || t === null) && landed(s, nu) && !(s.k === 'fail' && nu.getAttribute('data-state') === 'failed')) return null;
    if (t === null) return s;
    if (fresh && !nu && !s.moved) { s.moved = 1; s.day = after(s.day); want[s.day] = 1; return s; }
    if (fresh && s.moved) s.moved = 2;
    if (s.k === 'done') return fresh ? null : s;
    if (fresh) s.known = 1;
    if (s.k === 'send') { if (fresh || nu === undefined) { s.k = 'fail'; s.why = s.no; } return s; }
    if (fresh && !nu) late = true;
    if (s.k === 'away' && late) { s.k = 'fail'; s.why = fresh && !nu ? '이 장에서 빠져 받아졌는지 확인하지 못했다' : '받아졌는지 확인하지 못했다'; }
    if (late) s.maybe = 0;
    return s;
  }
  /* `day` 의 표를 모두 견준다. 화면에 행이 없는 채 못 전한 것은 말로 알리고 지운다. day 가 null 이면 화면의 장이 통째로 새로 섰다 — 언제 정한 것이든
     화면에 선 행과 견주고, 그 뒤로는 그 장에서 찾는다 */
  function weigh(day, t, find){
    Object.keys(S).forEach(function(k){
      var s = S[k], e = sent(s), here = row(k), n = s;
      if (day !== null && e.day !== day) return;
      if (day !== null || here) n = judge(s, find(k), t);
      if (day === null && here) { e.day = at('day'); e.moved = 0; }
      if (n && n.k === 'fail' && !here && !owed(n)) { if (W.wdFresh && W.wdFresh.toast) W.wdFresh.toast('#' + n.iid + ' 의 결정을 뒤집지 못했다 — ' + (n.why || '전하지 못했다')); n = null; }
      if (n) return;
      if (s.text && norm(note(k)) === s.text && here && landed(s, find(k) || here)) noteSet(k, '');
      delete S[k];
    });
  }
  var want = {}, loading = false, poll = 0;
  /* `day` 의 장을 받는다. 날을 주소에 적어, 그새 하루가 넘어가도 뒤집던 그 장이 온다 */
  function load(day){
    want[day] = 1;
    if (loading) return;
    loading = true; clearTimeout(poll); poll = 0;
    day = Object.keys(want)[0]; delete want[day];
    var t = ++clock, tks = ready.splice(0), url = new URL(W.location.href), C = W.AbortController ? new AbortController() : null, lim = C && setTimeout(function(){ C.abort(); }, 15000), here = null;
    url.searchParams.set('day', day); url.searchParams.delete('row');
    fetch(url.href, {credentials: 'same-origin', cache: 'no-store', signal: C ? C.signal : undefined}).then(function(r){
      if (r.status !== 200) throw new Error(r.status);
      return r.text();
    }).then(function(x){
      var doc = new DOMParser().parseFromString(x, 'text/html'), r = doc.querySelector('[data-ev]');
      if (!r) throw new Error('no sheet');
      if (r.getAttribute('data-day') === at('day')) here = doc;               /* 아직 안 온 날이나 이레가 지난 날을 청하면 오늘 장이 온다 */
      weigh(day, t, function(k){ return doc.querySelector('.ev-row[data-row="' + k + '"]'); });
      take(doc, t, !!here);
    }).catch(function(){
      weigh(day, t, function(){ return undefined; });
      each(D.querySelectorAll('.ev-row'), function(li){ paint(keyOf(li)); });
    }).then(function(){
      clearTimeout(lim);
      tks.forEach(function(x){ try { W.wdFresh.adopt(x, here); } catch (y) {} });
      paint('');
      loading = false;
      var ds = Object.keys(want), l = owing(), age;
      if (ds.length) { load(ds[0]); return; }
      if (!l.length || D.hidden) return;                                     /* 가려졌으면 드러날 때 `back` 이 본다 */
      age = Date.now() - Math.max.apply(null, l.map(function(s){ return s.t0; }));
      poll = setTimeout(look, Math.min(1500 + age / 4, 6000));
    });
  }
  function sig(li){ return [tpl(li).innerHTML, li.getAttribute('data-state'), li.getAttribute('data-pick'), said(li)].join('\n'); }
  /* 받은 장을 화면에 옮긴다. same: 화면과 같은 날의 장이다 — 다른 날의 장에서는 화면에 선 행만 옮긴다 */
  function take(doc, t, same){
    var a = D.activeElement, held = a && a.matches && a.matches('.ev-rm') ? keyOf(a.closest('.ev-row')) : '', opt = a && a.closest && a.closest('.ev-pan') ? a.getAttribute('data-opt') || (a.matches('textarea') ? 't' : 'h') : '', turned = false;
    each(doc.querySelectorAll('.ev-row'), function(nu){
      var k = keyOf(nu), s = S[k], old = row(k);
      if (s && s.k === 'grace') s = s.prev;
      if (!old || s && (s.k === 'send' && !s.no || t < s.got) || sig(old) === sig(nu)) return;      /* 답보다 먼저 청한 장의 행은 옛것이다 */
      var li = D.importNode(nu, true);
      if (old.hasAttribute('data-wd-fout')) li.setAttribute('data-wd-fout', '');
      old.replaceWith(li);
      if (k === cur) turned = true;
    });
    if (same) tops(doc);
    settle(turned, opt);
    if (held && row(held) && !row(held).contains(D.activeElement)) row(held).querySelector('.ev-rm').focus({preventScroll: true});
  }
  /* 묶음 머리의 뒤집은 수, 건수, 브레이크 띠 */
  function tops(doc){
    each(doc.querySelectorAll('.ev-g'), function(g){
      var mine = D.querySelector('.ev-g[data-group="' + g.getAttribute('data-group') + '"]'), n = g.querySelector('.ev-gh [data-flipped]'), o = mine && mine.querySelector('.ev-gh [data-flipped]');
      if (!mine) return;
      if (o) o.remove();
      if (n) mine.querySelector('.ev-gh > .num').insertAdjacentElement('afterend', D.importNode(n, true));
    });
    var c = doc.querySelector('[data-count]'), c0 = D.querySelector('[data-count]');
    if (c && c0) c0.textContent = c.textContent;
    each(list().querySelectorAll('.ev-band'), function(b){ b.remove(); });      /* 이 뒤집기로 그 종류가 꺼졌을 수 있다 */
    each(Array.prototype.slice.call(doc.querySelectorAll('.ev-band')).reverse(), function(b){ list().insertBefore(D.importNode(b, true), list().firstChild); });
  }
  /* 행이 새로 섰다 — 유예를 다시 그리고 판을 맞춘다. turned: 지금 판의 행이 바뀌었다 */
  function settle(turned, opt){
    each(D.querySelectorAll('.ev-row'), paintRow);
    mark();
    var li = row(cur), p = pan(), to, was = opt === 't' && p ? p.querySelector('textarea') : null, sel = was && [was.selectionStart, was.selectionEnd];
    if (li && p && turned) {
      if (WIDE.matches) fill(li);
      else { var box = D.querySelector('.sheet'), y = box.scrollTop; W.esqSheet.swap(tpl(li).innerHTML); p = D.querySelector('.sheet .ev-pan'); dress(p, li); swipe(p, p.querySelector('.ev-pb')); box.scrollTop = y; }
      p = pan(); to = was && p.querySelector('textarea');
      if (to) { to.closest('details').open = true; to.focus({preventScroll: true}); to.setSelectionRange(sel[0], sel[1]); }      /* 치던 글에 그대로 둔다 */
      else if ((to = opt && (p.querySelector('.ev-opt[data-opt="' + opt + '"]') || p.querySelector('h2')))) to.focus({preventScroll: true});
    } else { seat(); if (li && li === row(cur) && pan()) dress(pan(), li); }
    paint('');
    watch();
  }

  /* ── 본 것 ── */
  var seen = {}, out = [], timer = 0, eye = null;
  function tell(now){
    clearTimeout(timer); timer = 0;
    if (!out.length || !at('seen')) return;
    var l = out.splice(0), f = new URLSearchParams({token: at('token'), dids: l.join(',')});
    if (now) { try { if (navigator.sendBeacon(at('seen'), f)) return; } catch (x) {} }
    fetch(at('seen'), {method: 'POST', body: f, credentials: 'same-origin', keepalive: true}).then(function(r){
      if (r.status >= 500) throw new Error(r.status);
    }).catch(function(){ if (now) return; out = l.concat(out); timer = setTimeout(tell, 15000); });
  }
  function watch(){
    if (!W.IntersectionObserver) return;
    if (eye) eye.disconnect();
    if (D.hidden) { eye = null; return; }                                  /* 가려진 칸(폰 껍데기)의 행은 본 것이 아니다 — 드러나면 다시 건다 */
    eye = new IntersectionObserver(function(es){
      es.forEach(function(e){
        var d = e.target.getAttribute('data-did');
        if (!e.isIntersecting || D.hidden) return;
        eye.unobserve(e.target);
        if (seen[d]) return;
        seen[d] = 1; out.push(d);
        if (!timer) timer = setTimeout(tell, 1000);
      });
    }, {threshold: 0.5});
    shown().forEach(function(li){ var d = li.getAttribute('data-did'); if (+d && !seen[d]) eye.observe(li); });
  }

  /* ── 누름 ── */
  D.addEventListener('click', function(e){
    var t = e.target && e.target.closest ? e.target : null;
    if (t && Date.now() - ate < K().eat && t.closest('.sheet .ev-pan')) { ate = 0; e.preventDefault(); e.stopPropagation(); }      /* 넘긴 손가락의 누름 */
  }, true);
  D.addEventListener('click', function(e){
    var t = e.target && e.target.closest ? e.target : null, x, v;
    if (!t || e.defaultPrevented) return;
    if ((x = t.closest('[data-ev-undo]'))) { undo(x.getAttribute('data-ev-undo')); return; }
    if ((x = t.closest('[data-ev-now]'))) { send(x.getAttribute('data-ev-now')); return; }
    if ((x = t.closest('[data-ev-again]'))) { resend(x.getAttribute('data-ev-again')); return; }
    if ((x = t.closest('[data-ev-step]'))) { step(+x.getAttribute('data-ev-step')); return; }
    if (t.closest('[data-ev-close]') || (sheetOn && t.closest('.sheet .shandle'))) { if (W.esqSheet) W.esqSheet.close(); return; }
    if (t.closest('.ev-pan [data-ev-all]')) { allOf = allOf === cur ? '' : cur; clip(pan(), cur); return; }
    if ((x = t.closest('.ev-rm'))) {
      show(keyOf(x.closest('.ev-row')));
      /* 넓은 화면에서 Tab 은 행마다 판을 갈아, 가운데 행의 판에 든 링크와 「다 보기」에 못 닿는다 — 글쇠로 누른 행(`detail` 0)은 판으로 들어간다. Esc 가 되돌린다 */
      if (WIDE.matches && !e.detail && (v = pan())) v.querySelector('h2').focus({preventScroll: true});
      return;
    }
    if ((x = t.closest('.ev-pan .ev-opt'))) { flip(cur, +x.getAttribute('data-opt'), ''); return; }
    if ((x = t.closest('.ev-pan [data-textflip]'))) {
      x = x.closest('.ev-note').querySelector('textarea'); v = x.value.trim();
      if (v) flip(cur, 0, v); else x.focus();
    }
  });
  D.addEventListener('input', function(e){
    var t = e.target, li = row(cur);
    if (!t || !t.matches || !t.matches('.ev-pan .ev-note textarea') || !li) return;
    var ok = noteSet(cur, norm(t.value) === said(li) ? '' : t.value);
    if (W.wdKeep) W.wdKeep.own(t.closest('.ev-pan'), ok);
  });
  /* 보내는 중인 결정은 다시 묻게 하지 않는다 */
  D.addEventListener('submit', function(e){ if (e.target.matches && e.target.matches('.ev-pan form.rev') && moving(S[cur])) e.preventDefault(); }, true);
  D.addEventListener('focusin', function(e){ var b = e.target; if (WIDE.matches && b && b.matches && b.matches('.ev-rm')) show(keyOf(b.closest('.ev-row'))); });

  /* ── 글쇠 — 행 옮기기(j·k·화살표·Home·End)와 f 는 키 층(web/keys.js)이 하고 판은 초점을 따라간다. 여기는 판의 글쇠만 먼저 받는다 ── */
  function covered(){
    var c = D.body.classList;
    return c.contains('hk-g') || c.contains('hinting') || H.classList.contains('sw-open') || !!D.querySelector('details.rowmenu[open]')
      || Array.prototype.some.call(D.querySelectorAll('dialog[open],[aria-modal=true]'), function(d){ return d.getClientRects().length > 0; });
  }
  D.addEventListener('keydown', function(e){
    if (e.defaultPrevented || e.isComposing || e.keyCode === 229 || e.ctrlKey || e.metaKey || e.altKey || covered()) return;
    var B = W._kb0, a = e.target, p = pan(), li = row(cur), g = p && S[cur] && S[cur].k === 'grace' ? cur : graced().pop(), c, hit = false;
    if (!B) return;
    if (B.isEdit(a)) {
      if (e.key === 'Escape' && p && li && p.contains(a)) { e.preventDefault(); e.stopPropagation(); home(li); }
      return;
    }
    if (!p && D.querySelector('.sheet.on')) return;                          /* 남의 시트가 섰다 */
    /* 시트가 닫힌 좁은 화면의 행 — Enter 는 그 행을 연다. 유예 중인 행이면 그 행의 것을 보낸다 */
    var on = !WIDE.matches && a.matches && a.matches('.ev-rm') ? keyOf(a.closest('.ev-row')) : '';
    if (on && S[on] && S[on].k === 'grace') g = on;
    if (e.key === 'Escape') { if (g) { undo(g); hit = true; } else if (WIDE.matches && p && li && p.contains(a)) { home(li); hit = true; } }
    else if (!H.classList.contains('hkon') || e.repeat && !/^Key[JK]$/.test(e.code)) return;
    /* 보기에 선 Enter 는 그 보기를 누른다. 이미 고른 보기면 지금 보낸다 */
    else if (e.key === 'Enter') { if (g && (!on || on === g) && (a === D.body || a.matches('.ev-rm,.ev-pan h2') || g === cur && a.matches('.ev-pan .ev-opt.ev-on'))) { send(g); hit = true; } }
    else if (p && li) {
      c = B.ch(e);
      if (/^[1-9]$/.test(c) && p.querySelector('.ev-opt[data-opt="' + c + '"]')) { flip(cur, +c, ''); hit = true; try { W._keyActs.used('num'); } catch (x) {} }
      else if (c === 'r' && p.querySelector('.ev-note')) { p.querySelector('.ev-note').open = true; p.querySelector('.ev-note textarea').focus(); hit = true; }
      else if (c === 'u' && p.querySelector('form.rev')) { if (!moving(S[cur])) p.querySelector('form.rev').requestSubmit(); hit = true; }
      else if (sheetOn && (c === 'j' || c === 'k')) { step(c === 'j' ? 1 : -1); hit = true; }
    }
    if (hit) { e.preventDefault(); e.stopPropagation(); }
  }, true);

  /* ── 살아 있는 동안 ── */
  D.addEventListener('visibilitychange', function(){ if (D.hidden) leave(); else { back(); watch(); } });
  W.addEventListener('pagehide', leave);
  W.addEventListener('pageshow', function(e){ if (e.persisted) back(); });
  D.addEventListener('scroll', function(e){ if (e.target === list()) top0 = e.target.scrollTop; }, true);
  function follow(){                                                       /* 거르기와 접이가 행을 숨기거나 보였다 */
    var soon = 0;
    new MutationObserver(function(){ if (!soon) soon = W.requestAnimationFrame(function(){ soon = 0; seat(); measure(); watch(); if (sheetOn && row(cur) && pan()) dress(pan(), row(cur)); }); })
      .observe(list(), {attributes: true, subtree: true, attributeFilter: ['data-wd-fout', 'open']});
  }
  D.addEventListener('wd:regrown', function(){
    if (!list()) return;
    weigh(null, null, row);
    if (WIDE.matches) list().scrollTop = top0;
    measure(); follow(); settle(true, '');
    look();
  });
  WIDE.addEventListener('change', function(){
    if (WIDE.matches) { if (sheetOn) W.esqSheet.close(); measure(); }
    else { side().textContent = ''; side()._key = ''; }
    mark(); seat();
  });
  W.addEventListener('resize', function(){ measure(); if (cur && pan()) clip(pan(), cur); });
  /* 알림이 가리킨 줄을 연다. 주소에는 그 날을 남긴다 — 줄 표지만 지우면 다시 받을 때 오늘 장이 온다. `row=` 는 `keep=` 이 된다 */
  function arrive(){
    var key = at('open-row'), li = row(key), g = li && li.closest('details.ev-g'), u;
    if (!li) return;
    try {
      u = new URL(W.location.href);
      u.searchParams.set('keep', u.searchParams.get('row')); u.searchParams.delete('row'); u.searchParams.set('day', at('day'));
      W.history.replaceState(W.history.state, '', u.pathname + u.search + u.hash);
    } catch (x) {}
    if (g) g.open = true;
    show(key);
    if (WIDE.matches) { var b = li.querySelector('.ev-rm'); b.focus({preventScroll: true}); }
    li.scrollIntoView({block: 'nearest'});
  }
  function begin(){ measure(); follow(); settle(false, ''); arrive(); }
  if (D.readyState === 'loading') D.addEventListener('DOMContentLoaded', begin); else begin();
})();
