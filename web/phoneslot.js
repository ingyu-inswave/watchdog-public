/* 폰 하단 오른쪽 끝 단추 — 조수와 대화 바꾸기(이슈 #20544). 정본은 specs/2026-12-18-plain-chat-20544-mockups/phone-slot/decisions.md 다.
   단추는 `ui.sec_html()` 의 `a.secbtn[data-slot]` 하나고 첫 그림은 서버가 설정 `chat.phone_slot` 대로 낸다.
     1. 길게 누르기(0.5초) — 떼기 전에 둘이 바뀌고 설정에 남는다(`POST /talk/slot`). 바꾸기만 하고 열지 않는다. 누르는 동안 바닥 띠(`.hb`)가
        찬다. 8px 넘게 움직이면 길게 누르기만 취소된다: 0.5초 안에 떼면 보통 누름, 넘겨 떼면 아무 일도 없다(판단 8·18).
     2. 알림 — 단추 위 한 줄 4초, 이 폰에서 처음이면 둘째 줄과 10초(판단 9·11). 먼저 바꾸고, 저장이 안 되면 되돌리고 까닭을 말한다(판단 16).
        연달아 바꾸면 마지막 값이 남게 하나씩 보낸다.
     3. 조수일 때의 누름과 표지는 web/secretary.js 몫 그대로다. 대화일 때는 여기서 한다 — 누르면 `/talk`, 이미 목록이면 있던 화면으로, 대화를
        보고 있으면 목록으로(판단 5·6). 표지는 하나만 선다: 나를 기다림 수, 없으면 「새 답」(판단 3). 값은 메뉴 숫자(`wdMenuCnt.talk`)의 것이다.
     4. 대화를 두면 조수는 폰 메뉴 첫 단 「대화」 뒤에 선다(판단 12). 메뉴에서 숨겨 두었어도 선다. 그 줄과 「메뉴」 칸의 수는 web/menucnt.js 가 그린다.
     5. 다른 폰 화면은 `/secretary/state` 의 `slot` 을 듣고 알림 없이 따라온다(판단 15).
     6. 폰 단계 껍데기(web/stage.js)도 이 파일을 싣는다 — 단추가 껍데기에 서므로 손짓·알림·저장은 껍데기가 하고, 칸 문서의 감춘 단추에는 값만
        넣어 준다(`put`). 껍데기의 대화 누름은 칸을 쌓고 걷는 일이라 stage.js `onSecClick` 이 한다.
   DOM 없는 판정은 `pure` 다(tests/test_phone_slot.py 가 node 로 잰다). */
(function(){
  if (typeof window === 'undefined' || window.wdSlot) return;
  var SEC = 'secretary', CHAT = 'chat', NM = {secretary: '조수', chat: '대화'}, WAIT = '나를 기다림', NEWS = '새 답';
  var TALK = /*app*/'/talk', HOME = /*app*/'/secretary', ISSUES = /*app*/'/issues', SAVE = /*app*/'/talk/slot';
  var FROM = 'wd.talk.from', HINT = 'wd.slot.hint', LIMIT_MS = 10000;

  /* ── 순수 판정 ── */
  function other(k){ return k === CHAT ? SEC : CHAT; }
  function ro(k){ return NM[k] + '로'; }
  /* 앱 경로 → 대화의 어디인가: 목록 `list`, 대화 하나 `conv`, 그 밖 '' */
  function where(p){ p = String(p || ''); return p === TALK ? 'list' : /^\/talk\/\d+(?:\/|$)/.test(p) ? 'conv' : ''; }
  /* 대화일 때 단추가 말하는 것(판단 3·4) — st {wait, fresh, at, back} */
  function look(st){
    var n = st.wait || 0, at = st.at || '', news = !at && !n && !!st.fresh, nm = NM[CHAT];
    return {bn: news ? NEWS : nm, fill: !!at || news, cnt: !at && n ? (n > 99 ? '99+' : String(n)) : '', cur: at === 'list',
            label: at === 'conv' ? nm + ' 목록' : at === 'list' ? '돌아가기 · ' + (st.back || '이슈')
              : nm + (n ? ' — ' + WAIT + ' ' + n : news ? ' — ' + NEWS : '')};
  }
  /* 대화일 때의 누름(판단 5·6·14) — at 은 지금 자리, win 은 조수 창이 열렸나, since 는 목록을 연 지 몇 ms */
  function press(at, win, since){
    if (win) return at ? {close: true} : {close: true, go: 'list'};
    if (at === 'list') return since < K('again') ? {} : {go: 'back'};
    return {go: 'list'};
  }
  /* 알림 두 줄 — k 는 바뀐 쪽(빈 값이면 못 바꿨다), first 는 이 폰에서 처음인가 */
  function note(k, first){
    if (!k) return ['못 바꿨다', '연결을 확인하고 다시 길게 누른다.'];
    var away = NM[other(k)];
    return [ro(k) + ' 바꿨다', first ? away + '는 메뉴의 「이슈」 아래에 있다. 다시 길게 누르면 돌아온다.' : ''];
  }
  /* 서버 답의 자리 값을 받을까 — 저장하는 동안, 누르고 있는 동안, 저장보다 앞서 센 답이면 버린다 */
  function accept(b, st){ return !st.saving && !st.holding && !(b.at <= st.saved); }
  function K(n){ var f = window.esqFeel; return f && f.K[n] != null ? f.K[n] : {hold: 500, slop: 8, buzz: 10, note: 4000, noteAct: 10000, again: 600, eat: 450}[n]; }
  /* 누르고 있다는 기록(`hd`)이 낡았나 — 뗐다는 소식(pointerup·pointercancel)이 못 온 것이다(앱 전환 도중 등). 길게 누르는 시간과 떼기 뒤 여유 1.5초를 넘긴 기록은
     버린다(안 버리면 새 누름이 `hd` 에 막혀 길게 누르기가 새로 읽기 전까지 죽는다) */
  function lost(hd, now, hold){ return !!hd && now - hd.at > hold + 1500; }
  /* 이 폰의 첫 안내를 보일 때 — 이미 본 표식이 없고, 이번 저장이 끝나기 전에 또 바꾼 것도 아닐 때 */
  function firstHint(seen, due){ return !seen && !due; }
  var pure = {look: look, where: where, press: press, note: note, accept: accept, lost: lost, firstHint: firstHint};
  window.wdSlotPure = pure;
  if (typeof document === 'undefined') return;

  var W = window, D = document, WDB = W.WD_BASE || '';
  var MQ = W.matchMedia ? matchMedia('(max-width:1179px) and (pointer:coarse)') : null;
  var still = W.matchMedia ? matchMedia('(prefers-reduced-motion:reduce)') : null;
  var good = '', saved = 0, saving = false, want = null, hd = null, eat = 0, el0 = null, noteT = 0, shellSt = null, hintDue = false;

  function phone(){ return !!(MQ && MQ.matches); }
  function btn(){ if (!el0 || !el0.isConnected) el0 = D.querySelector('a.secbtn[data-slot]'); return el0; }
  function kind(){ var b = btn(); return b ? b.getAttribute('data-slot') : SEC; }
  function shell(){ return !!(D.body && D.body.classList.contains('stage-shell')); }
  function here(){ var p = location.pathname; return WDB && p.indexOf(WDB) === 0 ? p.slice(WDB.length) || '/' : p; }
  function store(box, k, v){ try { if (v === undefined) return box.getItem(k); box.setItem(k, v); } catch (e) { return null; } }
  function token(){ var e = D.querySelector('[data-token]'); return e ? e.getAttribute('data-token') : ''; }
  function nav(u){ location.href = W.__off ? W.__off(u) : u; }
  function readFrom(){
    var f = null;
    try { f = JSON.parse(store(sessionStorage, FROM) || 'null'); } catch (e) { f = null; }
    return f && typeof f.url === 'string' && /^\/(?!\/)/.test(f.url) ? f : null;
  }
  /* 드로어 줄의 이름은 `span.dlb` 가 싼다(이슈 #20485) — 없으면(바깥 링크) 글 마디 */
  function nameOf(a){
    var l = a.querySelector('.dlb'), t = '';
    if (l) return l.textContent;
    Array.prototype.forEach.call(a.childNodes, function(n){ if (n.nodeType === 3) t += n.nodeValue; });
    return t;
  }
  /* 지금 화면 줄은 `div.ritem` 이 싼다(이슈 #20485 판단 29) — 줄을 옮기거나 그 뒤에 세울 때는 싸개가 자리다 */
  function seat(a){ return a.closest('.ritem') || a; }
  /* `/talk` 로 떠나기 직전 — 돌아갈 주소와 이름, 연 때. 대화 화면끼리 옮길 때는 처음 들어온 곳을 둔다 */
  function from(){
    var p = here(), on = D.querySelector('aside.drawer a.ditem.on'), t = '';
    if (where(p)) return;
    if (on) t = nameOf(on);
    store(sessionStorage, FROM, JSON.stringify({url: location.pathname + location.search + location.hash, t: Date.now(),
      name: W.wdSec ? W.wdSec.pure.fromName(p, t.trim()) : t.trim()}));
  }
  function secOpen(){ var w = W.wdSecWin; return !!(w && w.isOpen && w.isOpen()); }

  /* ── 칠하기 ── */
  function attr(b, k, v){ if (v == null) b.removeAttribute(k); else if (b.getAttribute(k) !== v) b.setAttribute(k, v); }
  /* 단추를 k 꼴로 다시 짓는다 — `ui.sec_html()` 의 두 꼴과 같다. 표지는 감춘 채 서고 그 뒤에 주인이 칠한다 */
  function dress(b, k){
    var sec = k === SEC, ic = b.querySelector('.bi>.msr');
    attr(b, 'href', WDB + (sec ? HOME : TALK));
    attr(b, 'data-slot', k);
    attr(b, 'data-sec', sec ? '' : null);
    attr(b, 'role', sec ? 'button' : null);
    attr(b, 'aria-pressed', sec ? 'false' : null);
    attr(b, 'aria-current', null);
    attr(b, 'aria-label', NM[k]);
    attr(b, 'aria-description', '길게 누르면 ' + ro(other(k)) + ' 바뀐다');
    b.classList.remove('on');
    ic.textContent = sec ? 'room_service' : 'chat_bubble';
    ic.classList.remove('msr--fill');
    b.querySelector('.bn').textContent = NM[k];
    Array.prototype.forEach.call(b.querySelectorAll('.dot,.cnt,.sx'), function(x){ x.hidden = true; });
  }
  function marks(){ return W.wdMenuCnt && W.wdMenuCnt.talk ? W.wdMenuCnt.talk() : {wait: 0, fresh: false}; }
  function paint(){
    var b = btn(), m, f, v, c;
    if (!b || kind() !== CHAT) return;
    if (shell()) m = shellSt || {};
    else { m = marks(); f = readFrom(); m = {wait: m.wait, fresh: m.fresh, at: secOpen() ? '' : where(here()), back: f && f.name}; }
    v = look(m);
    c = b.querySelector('.cnt');
    b.querySelector('.bi>.msr').classList.toggle('msr--fill', v.fill);
    if (b.querySelector('.bn').textContent !== v.bn) b.querySelector('.bn').textContent = v.bn;
    c.hidden = !v.cnt; c.textContent = v.cnt;
    attr(b, 'aria-label', v.label);
    attr(b, 'aria-current', v.cur ? 'page' : null);
  }
  /* 폰 메뉴 첫 단의 조수 줄(판단 12) — 대화를 둔 동안만. 「도구 모두」에 있던 줄은 그동안 옮겨 온 셈이라 자리를 비워 둔다 */
  var row = null, gone = null;
  function rows(){
    var dr = D.querySelector('aside.drawer'), on = kind() === CHAT && phone(), at, had, n;
    if (!dr || on === !!row) return;
    if (on) {
      had = dr.querySelector('a.ditem[href="' + WDB + HOME + '"]');
      at = dr.querySelector('a.ditem[href="' + WDB + TALK + '"]') || dr.querySelector('a.ditem[href="' + WDB + ISSUES + '"]');
      if (!at || had && !had.classList.contains('tfold')) return;         /* 이미 보이는 줄이 있다 */
      n = D.createElement('a');
      n.className = at.className.replace(/\bon\b/, '').trim();
      n.setAttribute('href', WDB + HOME);
      n.innerHTML = '<span class="msr" aria-hidden="true">room_service</span> ';
      var nm = D.createElement('span'); nm.className = 'dlb'; nm.textContent = nm.title = had ? nameOf(had).trim() : NM[SEC];
      n.appendChild(nm);
      at = seat(at); row = n; at.parentNode.insertBefore(n, at.nextSibling);
      if (had) { had = seat(had); gone = {el: had, mark: D.createComment('조수')}; had.parentNode.replaceChild(gone.mark, had); }
    } else {
      row.remove(); row = null;
      if (gone) { gone.mark.parentNode.replaceChild(gone.el, gone.mark); gone = null; }
    }
    if (W.esqSheet && W.esqSheet.reread) W.esqSheet.reread();
  }
  function settle(){
    rows();
    paint();
    try { W.dispatchEvent(new Event('wd:slot')); } catch (e) { /* 알릴 곳이 없다 */ }      /* 조수 공용 스크립트가 제 표지를 다시 칠한다 */
    if (W.wdMenuCnt) W.wdMenuCnt.paint();
    var s = D.getElementById('set-chat_phone_slot'), i, was;       /* 설정 화면을 연 채 바꿨다 — 그 줄의 「전 값」과 안 고친 값을 새 값으로 */
    if (!s || !s.options) return;
    was = Array.prototype.some.call(s.options, function(o){ return o.selected !== o.defaultSelected; });
    for (i = 0; i < s.options.length; i++) { s.options[i].defaultSelected = s.options[i].value === kind(); if (!was) s.options[i].selected = s.options[i].defaultSelected; }
    s.dispatchEvent(new Event('input', {bubbles: true}));
  }
  /* 단추를 바꾼다. at 을 주면 그보다 앞서 센 답은 버린다(껍데기가 칸 문서에 넣어 줄 때) */
  function put(k, at){
    var b = btn();
    if (at != null) saved = at;
    if (!b || !NM[k]) return;
    if (!saving) good = k;
    if (kind() === k) return;
    dress(b, k);
    settle();
  }
  function frames(k, at){
    if (!shell()) return;
    Array.prototype.forEach.call(D.querySelectorAll('#sg-slots iframe'), function(f){
      try { var s = f.contentWindow.wdSlot; if (s) s.put(k, at); } catch (e) { /* 다른 출처이거나 아직 안 실렸다 */ }
    });
  }

  /* ── 알림 ── */
  function panes(){ var a = [W]; if (shell()) Array.prototype.forEach.call(D.querySelectorAll('#sg-slots .sg-slot:not(.off) iframe'), function(f){ a.push(f.contentWindow); }); return a; }
  /* 쓰는 줄이 바닥에 있으면(대화 화면, 조수 창, 설정의 저장 줄) 그 위로 */
  function lifted(){
    return panes().some(function(w){
      try {
        var d = w.document, bar = d.querySelector('.set-bar');
        return !!(where(w === W ? here() : w.location.pathname.slice(WDB.length)) || w.wdSecWin && w.wdSecWin.isOpen() || bar && bar.offsetHeight);
      } catch (e) { return false; }
    });
  }
  function say(k, first){
    var t = note(k, first), e = D.createElement('div'), b = D.createElement('b'), s, old = D.querySelector('.slotnote');
    if (old) old.remove();
    clearTimeout(noteT);
    e.className = 'slotnote' + (lifted() ? ' up' : '');
    e.setAttribute('role', 'status');
    D.body.appendChild(e);
    b.textContent = t[0]; e.appendChild(b);
    if (t[1]) { s = D.createElement('span'); s.textContent = t[1]; e.appendChild(s); }
    noteT = setTimeout(function(){ e.remove(); }, t[1] ? K('noteAct') : K('note'));
  }

  /* ── 바꾸기 ── */
  function send(){
    var k = want, ctl = W.AbortController ? new AbortController() : null, to, o;
    want = null; saving = true;
    to = setTimeout(function(){ if (ctl) ctl.abort(); }, LIMIT_MS);
    o = {method: 'POST', credentials: 'same-origin', body: new URLSearchParams({token: token(), value: k})};
    if (ctl) o.signal = ctl.signal;
    W.fetch(WDB + SAVE, o).then(function(r){ return r.ok ? r.json() : null; }).then(function(j){ done(j && j.ok ? j : null); }, function(){ done(null); });
    function done(j){
      clearTimeout(to);
      if (j) { good = k; saved = j.at || 0; if (hintDue) { store(localStorage, HINT, '1'); hintDue = false; } }
      if (want !== null && want !== good) { send(); return; }          /* 그사이 또 바꿨다 — 마지막 값이 남는다 */
      want = null; saving = false;
      if (!j) { var back = kind() !== good; put(good, 0); frames(good, 0); if (back) { swap(); say('', true); } return; }
      frames(good, saved);
    }
  }
  function swap(){ var b = btn(); b.classList.remove('slot-sw'); void b.offsetWidth; b.classList.add('slot-sw'); }
  function toggle(){
    var k = other(kind()), first = firstHint(store(localStorage, HINT), hintDue);
    if (!good) good = kind();
    if (first) hintDue = true;          /* 표식은 저장이 된 뒤에 쓴다(`send` 의 `done`) — 첫 저장이 실패하면 다음에 첫 안내를 다시 본다 */
    want = k;
    var run = !saving;
    saving = true;                      /* 저장하는 동안 온 옛 답의 자리 값은 버린다 */
    put(k); frames(k, Infinity);
    swap(); say(k, first);
    if (run) send();
  }

  /* ── 손짓 — 문서보다 먼저(창 캡처) 받는다: 단계 껍데기와 조수 스크립트의 click 은 문서에 걸려 있다 ── */
  function bar(v){ var b = btn(); if (b) b.style.setProperty('--hold', v); }
  W.addEventListener('pointerdown', function(e){
    var b = e.target && e.target.closest ? e.target.closest('a.secbtn[data-slot]') : null, me;
    eat = 0;
    if (lost(hd, Date.now(), K('hold'))) { clearTimeout(hd.tm); hd = null; bar(0); }
    if (!b || !phone() || e.button > 0 || hd) return;
    me = hd = {x: e.clientX, y: e.clientY, id: e.pointerId, at: Date.now(), fired: false, moved: false, tm: 0};
    (function fill(){
      if (hd !== me || me.fired || me.moved) return;
      bar(still && still.matches ? 1 : Math.min(1, (Date.now() - me.at) / K('hold')));
      requestAnimationFrame(fill);
    })();
    me.tm = setTimeout(function(){
      if (hd !== me || me.moved) return;
      me.fired = true; eat = Infinity;
      try { if (navigator.vibrate) navigator.vibrate(K('buzz')); } catch (x) { /* 진동 없음 */ }
      bar(0);
      toggle();
    }, K('hold'));
  }, true);
  W.addEventListener('pointermove', function(e){
    if (!hd || hd.fired || hd.moved || e.pointerId !== hd.id) return;
    if (Math.hypot(e.clientX - hd.x, e.clientY - hd.y) > K('slop')) { clearTimeout(hd.tm); hd.moved = true; bar(0); }
  }, true);
  function up(e){
    if (!hd || e.pointerId !== hd.id) return;
    clearTimeout(hd.tm);
    eat = hd.fired || hd.moved && Date.now() - hd.at >= K('hold') ? Date.now() + K('eat') : 0;
    hd = null; bar(0);
  }
  /* 취소는 저장이 아니다(이슈 #149) — 브라우저가 손짓을 가져갔을 뿐 손을 뗀 게 아니다. 타이머와 누르던 기록만 걷고, 바꾸기(`toggle`)와 뒤따를 click 삼키기는 하지 않는다 */
  function holdCancel(e){
    if (!hd || e.pointerId !== hd.id) return;
    clearTimeout(hd.tm); hd = null; eat = 0; bar(0);
  }
  /* 앱을 떠나거나 숨기면 뗐다는 소식이 안 올 수 있다 — 누르던 기록과 타이머를 버린다 */
  function drop(){ if (hd) { clearTimeout(hd.tm); hd = null; bar(0); } }
  W.addEventListener('pagehide', drop, true);
  D.addEventListener('visibilitychange', function(){ if (D.visibilityState === 'hidden') drop(); });
  W.addEventListener('pointerup', up, true);
  W.addEventListener('pointercancel', holdCancel, true);
  W.addEventListener('click', function(e){
    if (Date.now() >= eat) return;
    eat = 0; e.preventDefault(); e.stopImmediatePropagation();
  }, true);
  ['contextmenu', 'dragstart'].forEach(function(t){
    W.addEventListener(t, function(e){ if (phone() && e.target && e.target.closest && e.target.closest('a.secbtn[data-slot]')) e.preventDefault(); }, true);
  });

  /* ── 대화일 때의 누름(보통 쪽) ── */
  function tap(){
    var f = readFrom(), d = press(where(here()), secOpen(), f ? Date.now() - (f.t || 0) : Infinity), ran = false;
    function go(){
      if (ran) return;
      ran = true; W.removeEventListener('popstate', go);
      if (d.go === 'back') nav(f ? f.url : WDB + ISSUES);
      else if (d.go) { from(); nav(WDB + TALK); }
    }
    if (d.close) {
      /* 시트의 기록 칸이 걷힌 뒤에 떠난다 — 먼저 떠나면 걷는 뒤로 가기가 방금 낸 이동을 덮는다 */
      if (d.go && history.state) { W.addEventListener('popstate', go); setTimeout(go, 400); W.wdSecWin.close('click'); return; }
      W.wdSecWin.close('click');
    }
    go();
  }
  D.addEventListener('click', function(e){
    var a = e.target && e.target.closest ? e.target.closest('a[href]') : null;
    if (!a || e.defaultPrevented || e.button > 0 || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey || shell()) return;
    if (a === btn()) { if (kind() === CHAT) { e.preventDefault(); tap(); } return; }
    if (a.target !== '_blank' && a.origin === location.origin && a.pathname === WDB + TALK) from();      /* 메뉴·빠른 액션으로 가도 돌아올 곳을 안다 */
  });
  D.addEventListener('keydown', function(e){
    if (e.key !== ' ' || e.defaultPrevented || e.repeat || !btn() || e.target !== btn() || kind() !== CHAT) return;
    e.preventDefault(); e.target.click();
  });

  /* 껍데기가 맨 칸의 값을 베낀다(web/stage.js `secSync`) — 자리 값은 저장하거나 누르는 동안엔 안 받는다. at·back 은 껍데기가 아는 자리다 */
  function mirror(w, at, back){
    var s = w && w.wdSlot, m;
    if (!s) return;
    if (accept({at: 1}, {saving: saving, holding: !!hd, saved: 0}) && s.kind() !== kind()) put(s.kind());
    m = s.marks();
    shellSt = {wait: m.wait, fresh: m.fresh, at: w.wdSecWin && w.wdSecWin.isOpen() ? '' : at, back: back};
    paint();
  }
  W.wdSlot = {kind: kind, put: put, paint: paint, marks: marks, mirror: mirror, pure: pure};

  function ready(){
    if (!btn()) return;
    good = kind();
    rows(); paint();
    if (W.wdMenuCnt) W.wdMenuCnt.paint();
    if (W.wdSec) W.wdSec.on(function(b){
      if (b && NM[b.slot] && accept(b, {saving: saving, holding: !!hd, saved: saved})) put(b.slot);
      if (kind() === CHAT && W.wdMenuCnt) W.wdMenuCnt.paint();      /* 조수의 볼 것은 메뉴가 대신 말한다(판단 13) */
    });
    W.addEventListener('wd:secwin', paint);
  }
  if (D.readyState === 'loading') D.addEventListener('DOMContentLoaded', ready); else ready();
})();
