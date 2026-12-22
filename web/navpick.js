/* 폰 하단 줄의 고르개(이슈 #20564) — 누른 칸 바로 위에 서는 세로 목록 하나. 끝 단추(web/phoneslot.js)가 조수·대화·지원을 고르고, 하단 칸은 그 화면의
   보기를 고른다. 정본은 specs/2026-12-21-bottom-nav-20564-mockups/decisions.md 판단 8~10·9절이다. 셸 번들과 폰 단계 껍데기 문서(stageshell.py)가
   함께 싣는다 — 단추가 선 문서가 고르개도 세운다.

     wdNavPick.open({anchor, label, rows, held, pick}) → 섰으면 참
       anchor  연 단추. `nav` 안의 칸이면 칸 가운데(왼쪽 최소 8px), 밖의 단추면 그 오른쪽 끝에 맞춘다
       rows    [{key, name, ic?, n?, tone?, bad?, news?, say?, on}] — n 은 수(tone 이 'see' 면 강조색, 아니면 호박), bad 는 문제 수, news 는 「새 답」,
               say 는 이름 뒤에 읽는 글, on 은 지금 것, off 는 못 고르는 줄(잠금 — 눌러도 아무 일도 없고 고르개는 남는다)
       lock    {text, href} — 팀이 잠근 자리(이슈 #20575). 줄 밑에 링크 한 줄이 서고(자판 화살표도 거기까지 간다), `off` 줄은 못 고른다
       held    누르고 있는 손가락 {id, x, y}(x·y 는 누른 자리). 자판이나 마우스 오른쪽 단추로 열면 없다
       pick    고른 뒤 부른다 pick(key) — 고르개의 기록 칸이 걷힌 뒤라 여기서 바로 이동해도 된다
     wdNavPick.close() → 닫고, 기록 칸이 걷히면 풀리는 약속. 연 것도 걷는 중인 것도 없으면 null
     wdNavPick.isOpen()
     wdNavPick.hold({find, open}) → 길게 누르기(0.5초)를 건다. 끝 단추와 하단 칸이 같은 손짓을 쓴다
       find    find(누른 원소) → 길게 누르기를 받을 단추, 아니면 null
       open    open(단추, held) — 0.5초가 찼다. 자판의 메뉴 키나 마우스 오른쪽 단추면 held 가 null 이다. 여기서 위의 `open` 을 부른다
     wdNavPick.holding() → 누르고 있나(0.5초 전후 모두, 뗄 때까지)

   손짓: 고르개가 뜬 뒤 8px 넘게 움직이면 밀기다. 줄(좌우 16px 여유) 위에서 떼면 고르고, 밖에서 떼면 닫고, 연 단추 위에서 떼면 남는다. 안 움직이고
   떼면 남아 눌러 고른다. 취소(pointercancel)는 닫기만 한다(이슈 #149). 누르는 동안 단추의 바닥 띠(`.hb`, 값은 `--hold`)가 차고, 뜨기 전에 8px 넘게
   움직이면 취소다 — 그 뒤 0.5초를 넘겨 떼면 아무 일도 없다. 떼고 나서 따라오는 click 도 여기서 삼킨다. 처음 안내와 본 표식(`wd.fab.hint`)은 ＋ 판(web/fab.js)과 함께 쓴다.

   기록 칸: 열 때 `{np:1}` 하나를 쌓아 기기의 뒤로 한 번이 고르개만 닫는다. 껍데기 문서에서는 지금 단계 번호를 함께 싣는다(`{np:1, wdStage:<번호>}`) —
   그 칸을 걷어도 번호가 같아 껍데기(`stage.js` `onPop`)가 단계를 걷지 않는다. 껍데기가 움직이는 중이면 끝난 뒤에 쌓고, 고르개가 선 동안 껍데기가
   움직여야 하면(`stage.js` `run`) 먼저 이 칸을 걷는다. 남은 우리 칸(고르개를 연 채 다시 읽음, 앞으로 가기)에 앉으면 바로 걷는다.
   DOM 없는 판정은 `pure` 다(tests/test_navpick.py). */
(function(){
  if (typeof window === 'undefined' || window.wdNavPick) return;
  var W = window, SIDE = 16, HINT = 'wd.fab.hint', WAIT = 400, QUIET = 80;      /* 줄 옆 여유(px), popstate 를 기다리는 시한과 남의 칸이 이어 걷히는 틈(ms) */
  function K(n){ var f = W.esqFeel; return f && f.K[n] != null ? f.K[n] : {hold: 500, slop: 8, buzz: 10, buzzBack: 5, eat: 450}[n]; }

  /* ── 순수 판정 ── */
  /* 손가락이 가리키는 줄 번호, 없으면 -1 — box {left, right}, rows [{top, bottom}] */
  function hit(box, rows, x, y, side){
    if (x < box.left - side || x > box.right + side) return -1;
    for (var i = 0; i < rows.length; i++) if (y >= rows[i].top && y < rows[i].bottom) return i;
    return -1;
  }
  /* 뗀 자리가 연 단추 위인가 — 엄지가 구른 몫 8px 을 더 본다. 단추 아래로 벗어난 것은 화면 끝이라 위로 친다 */
  function over(r, x, y, slop){ return x >= r.left - slop && x <= r.right + slop && y >= r.top - slop; }
  /* 뗀 결과 — slid: 밀기였나, at: 줄 번호, over: 연 단추 위인가 */
  function release(st){ return !st.slid ? 'stay' : st.at >= 0 ? 'pick' : st.over ? 'stay' : 'close'; }
  /* 자리 — a 는 연 단추 {left, right}, top 은 하단 줄과 단추 가운데 높은 쪽의 위, end 면 단추 오른쪽 끝에 맞춘다 */
  function spot(st){
    var o = {bottom: st.vh - st.top + 8};
    if (st.end) o.right = Math.max(0, st.vw - st.a.right);
    else o.left = Math.max(8, Math.min((st.a.left + st.a.right - st.w) / 2, st.vw - st.w - 8));
    return o;
  }
  /* 화살표가 가는 줄 — i 는 지금 초점(없으면 -1). 옮기는 키가 아니면 -1 */
  function move(key, i, n){
    if (key === 'ArrowDown') return i < 0 ? 0 : (i + 1) % n;
    if (key === 'ArrowUp') return i < 0 ? n - 1 : (i + n - 1) % n;
    return key === 'Home' ? 0 : key === 'End' ? n - 1 : -1;
  }
  /* 걷고 내려앉은 칸이 남의 겹침 칸인가 — 그 주인(＋ 판의 `{fab:2}` 등)이 한 칸 더 걷을 수 있어 잠깐 기다린다 */
  function others(s){ for (var k in s || {}) if (k !== 'wdStage') return true; return false; }
  /* 누르고 있다는 기록(`hd`)이 낡았나 — 뗐다는 소식(pointerup·pointercancel)이 못 온 것이다(앱 전환 도중 등). 길게 누르는 시간과 떼기 뒤 여유
     1.5초를 넘겼으면 새 누름이 버린다 — 안 버리면 그 뒤로 길게 누르기가 영영 안 된다 */
  function lost(hd, now, hold){ return !!hd && now - hd.at > hold + 1500; }
  var pure = {lost: lost, hit: hit, over: over, release: release, spot: spot, move: move, others: others, SIDE: SIDE};
  if (typeof document === 'undefined') { W.wdNavPick = {pure: pure}; return; }

  var D = document, cur = null, fin = null, going = null, eat = 0, hd = null, holds = [];
  function state(){ try { return history.state; } catch (e) { return null; } }
  function buzz(n){ try { if (n && navigator.vibrate) navigator.vibrate(n); } catch (e) { /* 진동 없음 */ } }
  function seen(set){ try { if (set) localStorage.setItem(HINT, '1'); return !!localStorage.getItem(HINT); } catch (e) { return true; } }
  function focus(el){ try { el.focus({preventScroll: true}); } catch (e) { /* 초점을 못 받는 것 */ } }
  function el(tag, cls, text){ var e = D.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  function icon(name, cls){ var e = el('span', 'msr' + (cls || ''), name); e.setAttribute('aria-hidden', 'true'); return e; }

  /* ── 짓기 ── */
  function rowEl(r){
    var b = el('button', r.on ? 'on' : ''), n;
    b.type = 'button'; b.tabIndex = -1;
    b.setAttribute('role', 'menuitemradio');
    b.setAttribute('aria-checked', r.on ? 'true' : 'false');
    if (r.off) { b.classList.add('off'); b.setAttribute('aria-disabled', 'true'); }
    if (r.say) b.setAttribute('aria-label', r.name + ' — ' + r.say);
    if (r.ic) b.appendChild(icon(r.ic, r.news ? ' msr--fill' : ''));
    b.appendChild(el('span', 'npl', r.name));
    if (r.n) {
      n = el('b', 'npn' + (r.tone === 'see' ? ' see' : '') + (r.bad ? ' bad' : ''));
      n.setAttribute('aria-hidden', 'true');
      if (r.bad) n.appendChild(icon('warning', ' msr--fill'));
      n.appendChild(D.createTextNode(r.n > 99 ? '99+' : String(r.n)));
      b.appendChild(n);
    } else if (r.news) { n = el('b', 'npw', '새 답'); n.setAttribute('aria-hidden', 'true'); b.appendChild(n); }
    if (r.on) b.appendChild(icon('check'));
    return b;
  }
  function place(){
    if (!cur) return;
    var a = cur.o.anchor.getBoundingClientRect(), nav = D.querySelector('body>nav:not(.faces):not(.sg-faces)'), n = nav && nav.getBoundingClientRect();
    var p = spot({vw: D.documentElement.clientWidth, vh: D.documentElement.clientHeight, w: cur.box.offsetWidth, a: a,
                  top: n && n.height ? Math.min(a.top, n.top) : a.top, end: !cur.o.anchor.closest('nav')});
    ['left', 'right', 'bottom'].forEach(function(k){ cur.box.style[k] = p[k] == null ? '' : p[k] + 'px'; });
  }
  function open(o){
    if (cur || going || !o || !o.anchor || !o.rows || !o.rows.length) return false;
    var c = cur = {o: o, seated: false, hov: -1, veil: el('div', 'npveil'), box: el('div', 'navpick'), rows: null}, at = 0;
    c.box.setAttribute('role', 'menu');
    c.box.setAttribute('aria-label', o.label || '');
    c.box.tabIndex = -1;
    if (!seen()) c.box.appendChild(el('p', 'nph', '누른 채 밀어서 떼도 된다'));
    c.rows = o.rows.map(function(r, i){ if (r.on) at = i; return c.box.appendChild(rowEl(r)); });
    if (o.lock) {                                          /* 잠긴 자리의 한 줄 — 줄 아래 링크. 화살표 차례의 맨 끝이다 */
      c.link = el('a', 'nplock tlock', o.lock.text);
      c.link.setAttribute('href', o.lock.href);
      c.link.setAttribute('role', 'menuitem');
      c.link.tabIndex = -1;
      c.rows.push(c.box.appendChild(c.link));
    }
    D.body.appendChild(c.veil); D.body.appendChild(c.box);
    place();
    o.anchor.setAttribute('aria-expanded', 'true');
    fin = o.held ? {id: o.held.id, x: o.held.x, y: o.held.y, slid: false, c: c} : null;
    if (fin) buzz(K('buzz'));
    focus(fin ? c.box : c.rows[at]);
    seat(c);
    return true;
  }

  /* ── 기록 칸 ── */
  function seat(c){
    var g = W.wdStageShell, s;
    if (cur !== c) return;
    if (g && g.idle && !g.idle()) { setTimeout(function(){ seat(c); }, 50); return; }
    s = state();
    try {
      if (s && typeof s.wdStage === 'number') history.pushState({np: 1, wdStage: s.wdStage}, '');
      else history.pushState({np: 1}, '');
      c.seated = true;
    } catch (e) { /* 기록 못 씀 — 뒤로가 고르개만 닫지는 못한다 */ }
  }
  function shut(){
    var c = cur;
    cur = null;
    c.veil.remove(); c.box.remove();
    c.o.anchor.removeAttribute('aria-expanded');
    focus(c.o.anchor);
    return c;
  }
  function land(g){ if (going !== g) return; clearTimeout(g.t); going = null; g.done(); }
  function unseat(){
    var g = going = {};
    g.p = new Promise(function(res){ g.done = res; });
    g.t = setTimeout(function(){ land(g); }, WAIT);      /* popstate 가 안 오는 브라우저 */
    history.back();
    return g.p;
  }
  function close(){
    var c, s;
    if (!cur) return going ? going.p : null;
    c = shut(); s = state();
    return c.seated && s && s.np ? unseat() : Promise.resolve();
  }
  W.addEventListener('popstate', function(){
    var s = state(), g = going;
    /* 다음 차례에 푼다 — 이 popstate 안에서 이동하면 뒤로 가기의 굴림 되살리기와 다툰다(web/fab.js 와 같다) */
    if (g) { clearTimeout(g.t); g.t = setTimeout(function(){ land(g); }, others(s) ? QUIET : 0); return; }
    if (cur) { if (!(s && s.np)) shut(); return; }
    if (s && s.np) unseat();
  });
  function choose(i){
    var c = cur, r = c.o.rows[i];
    if (!r) { follow(c); return; }                         /* 링크 줄 */
    if (r.off) return;                                     /* 잠긴 줄 — 고르개는 남고 아무 일도 없다 */
    seen(true);
    close().then(function(){ c.o.pick(r.key); });
  }
  /* 링크 줄을 따라간다 — 닫은 뒤 진짜 링크 하나를 눌러 보낸다(껍데기의 링크 가로채기를 그대로 지난다) */
  function follow(c){
    var href = c.link && c.link.getAttribute('href');
    if (!href) return;
    close().then(function(){
      var a = D.createElement('a');
      a.href = href; a.style.display = 'none';
      D.body.appendChild(a); a.click(); a.remove();
    });
  }

  /* ── 길게 누르기 ── */
  function holder(e){
    var i, b, t = e.target && e.target.closest ? e.target : null;
    for (i = 0; t && i < holds.length; i++) if ((b = holds[i].find(t))) return {b: b, open: holds[i].open};
    return null;
  }
  function band(b, v){
    if (v && !b.querySelector('.hb')) { b.appendChild(el('i', 'hb')).setAttribute('aria-hidden', 'true'); }
    b.style.setProperty('--hold', v);
  }
  function unhold(){ if (hd) { clearTimeout(hd.t); band(hd.b, 0); hd = null; } }
  function press(e){
    var h, me, still = W.esqFeel && W.esqFeel.still && W.esqFeel.still();
    if (lost(hd, Date.now(), K('hold'))) unhold();
    if (e.button > 0 || hd || !(h = holder(e))) return;
    me = hd = {b: h.b, x: e.clientX, y: e.clientY, id: e.pointerId, at: Date.now(), fired: false, moved: false, t: 0};
    (function fill(){
      if (hd !== me || me.fired || me.moved) return;
      band(me.b, still ? 1 : Math.min(1, (Date.now() - me.at) / K('hold')));
      requestAnimationFrame(fill);
    })();
    me.t = setTimeout(function(){
      if (hd !== me || me.moved) return;
      me.fired = true;
      band(me.b, 0);
      h.open(me.b, {id: me.id, x: me.x, y: me.y});
    }, K('hold'));
  }
  /* 앱을 떠나거나 숨기면 뗐다는 소식이 안 올 수 있다 — 누르던 기록과 타이머를 버린다 */
  W.addEventListener('pagehide', unhold, true);
  D.addEventListener('visibilitychange', function(){ if (D.visibilityState === 'hidden') unhold(); });

  /* ── 손짓 — 창 캡처라 문서에 걸린 손잡이(당겨 새로 고침, 껍데기의 click)보다 먼저 받는다 ── */
  function mine(e){ return !!cur && !!e.target && (e.target === cur.veil || cur.box.contains(e.target)); }
  function hov(i){
    if (cur.hov === i) return;
    if (cur.hov >= 0) cur.rows[cur.hov].classList.remove('hov');
    cur.hov = i;
    if (i >= 0) { cur.rows[i].classList.add('hov'); buzz(K('buzzBack')); }
  }
  W.addEventListener('pointerdown', function(e){
    eat = 0;
    if (e.isPrimary !== false) fin = null;               /* 뗐다는 소식을 못 들은 손가락 */
    if (mine(e)) { e.stopImmediatePropagation(); return; }
    press(e);
  }, true);
  W.addEventListener('pointermove', function(e){
    if (hd && !hd.fired && !hd.moved && e.pointerId === hd.id && Math.hypot(e.clientX - hd.x, e.clientY - hd.y) > K('slop')) { clearTimeout(hd.t); hd.moved = true; band(hd.b, 0); }
    if (!fin || e.pointerId !== fin.id || !cur || cur !== fin.c) return;
    if (!fin.slid && Math.hypot(e.clientX - fin.x, e.clientY - fin.y) <= K('slop')) return;
    fin.slid = true;
    hov(hit(cur.box.getBoundingClientRect(), cur.rows.map(function(r){ return r.getBoundingClientRect(); }), e.clientX, e.clientY, SIDE));
  }, true);
  W.addEventListener('pointerup', function(e){
    var f = fin, r;
    if (hd && e.pointerId === hd.id) {
      if (hd.fired || (hd.moved && Date.now() - hd.at >= K('hold'))) eat = Date.now() + K('eat');
      unhold();
    }
    if (!f || e.pointerId !== f.id) return;
    fin = null; eat = Date.now() + K('eat');
    if (!cur || cur !== f.c) return;
    r = release({slid: f.slid, at: cur.hov, over: over(cur.o.anchor.getBoundingClientRect(), e.clientX, e.clientY, K('slop'))});
    if (r === 'pick') choose(cur.hov); else if (r === 'close') close();
  }, true);
  /* 취소는 고르기가 아니다(이슈 #149) — 브라우저가 손짓을 가져갔다. 누르던 기록을 걷고 닫기만 한다. 뒤따를 click 도 삼키지 않는다 */
  function cancel(e){
    if (hd && e.pointerId === hd.id) unhold();
    if (!fin || e.pointerId !== fin.id) return;
    var c = fin.c;
    fin = null;
    if (cur === c) close();
  }
  W.addEventListener('pointercancel', cancel, true);
  W.addEventListener('touchstart', function(e){ if (mine(e)) e.stopImmediatePropagation(); }, {capture: true, passive: true});
  /* 누른 채 미는 동안 브라우저가 굴리기로 가져가지 않게 — 하단 줄·끝 단추·막·고르개가 모두 `touch-action:none` 이라 손가락 줄이 처음부터 굴리기가 아니다.
     창 전체의 비수동 touchmove 는 모든 화면의 굴리기를 메인 스레드에 묶으니 두지 않는다(이슈 #20564 리뷰) */
  W.addEventListener('click', function(e){
    var b;
    /* 떼고 나서 따라온 click 이 먼저다 — 단추를 눌렀어도 뗄 때 그 자리는 막이라 막의 누름으로 온다(실측, 안 삼키면 떼자마자 닫힌다).
       고른 뒤 화면이 스스로 내는 click(보기 칩, 조수 단추)은 손가락 것이 아니라 삼키지 않는다 */
    if (Date.now() < eat && e.isTrusted !== false) { eat = 0; e.preventDefault(); e.stopImmediatePropagation(); return; }
    if (cur && cur.link && e.target && cur.link.contains(e.target)) return;      /* 링크 줄은 제 길로 간다 */
    if (mine(e)) {
      e.preventDefault(); e.stopImmediatePropagation();
      b = e.target.closest('button');
      if (b) choose(cur.rows.indexOf(b)); else if (e.target === cur.veil) close();
    }
  }, true);
  ['contextmenu', 'dragstart'].forEach(function(t){
    W.addEventListener(t, function(e){
      var h = mine(e) ? null : holder(e);
      if (!mine(e) && !h) return;
      e.preventDefault();
      if (h && t === 'contextmenu' && !hd) h.open(h.b, null);      /* 메뉴 키·오른쪽 단추. 손가락이 낸 것은 길게 누르기가 맡는다 */
    }, true);
  });
  /* 자판 — Enter·Space 는 단추의 click 이 맡는다. 고르개가 선 동안 화면의 단축키는 안 듣는다 */
  W.addEventListener('keydown', function(e){
    var i;
    if (!cur || e.ctrlKey || e.metaKey || e.altKey) return;
    e.stopImmediatePropagation();
    if (e.key === 'Tab') { close(); return; }             /* 초점이 단추로 돌아온 뒤 브라우저가 거기서 옮긴다 */
    if (e.key === 'Escape') { if (!e.defaultPrevented) { e.preventDefault(); close(); } return; }
    i = move(e.key, cur.rows.indexOf(D.activeElement), cur.rows.length);
    if (i >= 0) { e.preventDefault(); focus(cur.rows[i]); }
  }, true);
  W.addEventListener('resize', place);
  W.addEventListener('pagehide', function(){ fin = null; if (cur) shut(); });
  W.addEventListener('pageshow', function(e){ var s = state(); if (e.persisted && !cur && !going && s && s.np) unseat(); });

  W.wdNavPick = {open: open, close: close, isOpen: function(){ return !!cur; }, hold: function(o){ holds.push(o); }, holding: function(){ return !!hd; }, pure: pure};
  if ((state() || {}).np) unseat();                      /* 고르개를 연 채 다시 읽었다 */
})();
