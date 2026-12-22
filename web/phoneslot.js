/* 폰 하단 오른쪽 끝 단추 — 조수·대화·지원 가운데 하나(이슈 #20544, 지원과 고르개는 #20564). 정본은
   specs/2026-12-21-bottom-nav-20564-mockups/decisions.md 이고, 거기서 「선다」고 한 앞 판단은 specs/2026-12-18-plain-chat-20544-mockups/phone-slot/decisions.md 다.
   단추는 `ui.sec_html()` 의 `a.secbtn[data-slot]` 하나고 첫 그림은 서버가 설정 `chat.phone_slot` 대로 낸다.
     1. 길게 누르기(0.5초) — 셋 가운데 고르는 고르개(web/navpick.js)가 뜬다. 누르는 동안 바닥 띠(`.hb`)가 찬다. 뜨기 전에 8px 넘게 움직이면 취소된다:
        0.5초 안에 떼면 보통 누름, 넘겨 떼면 아무 일도 없다. 자판의 메뉴 키와 마우스 오른쪽 단추로도 열린다.
     2. 고르면 단추가 그것이 되고 바로 열린다(판단 11). 지금 것을 고르면 열기만 하고, 이미 연 화면이면 닫지 않는다. 먼저 바꾸고 설정에 남긴다
        (`POST /talk/slot`). 저장이 안 되면 단추만 되돌리고 까닭을 말한다(판단 12). 연달아 바꾸면 마지막 값이 남게 하나씩 보낸다. 끈 폰에서는 고르면
        문서가 바뀌므로 저장의 답을 잠깐만 기다리고 떠난다 — 답을 못 듣고 떠났으면 새 문서가 `wd.slot.sent` 를 보고 저장을 이어받는다.
     3. 조수일 때의 누름과 표지는 web/secretary.js 몫 그대로다. 대화와 지원은 여기서 한다 — 누르면 목록(`/talk`·`/field`), 이미 목록이면 있던 화면으로,
        목록에서 들어간 화면이면 목록으로. 표지는 하나만 선다: 대화는 나를 기다림 수나 「새 답」, 지원은 손댈 창 수나 문제 표지(판단 14). 값은 메뉴
        숫자(`wdMenuCnt.marks`)의 것이고 보는 동안은 감춘다. 보는 동안의 꼴은 셋이 같다 — 안쪽 테 2px(판단 17).
     4. 조수가 끝 단추가 아니면 폰 메뉴 첫 단 「대화」 뒤에 선다(판단 15). 메뉴에서 숨겨 두었어도 선다. 그 줄과 「메뉴」 칸의 수는 web/menucnt.js 가 그린다.
     5. 다른 폰 화면은 `/secretary/state` 의 `slot` 을 듣고 알림 없이 따라온다.
     6. 폰 단계 껍데기(web/stage.js)도 이 파일을 싣는다 — 단추가 껍데기에 서므로 손짓·고르개·저장은 껍데기가 하고, 칸 문서의 감춘 단추에는 값만
        넣어 준다(`put`). 표지는 맨 칸 문서의 것을 `mirror` 로 받고, 여는 일은 칸을 쌓고 걷는 일이라 stage.js `S.slot` 이 한다.
     7. 팀이 잠갔으면(이슈 #20575, 시안 12절 — 문서 뿌리 `data-team-lock` 에 `chat.phone_slot`, 아니면 저장이 `409` 로 거절당한 뒤부터) 고르개는 지금 줄 말고는
        못 고르게 흐려 두고 밑에 「팀이 잠갔다 — 설정에서 보기」(`/settings?at=chat.phone_slot`)를 단다. 저장하다 거절당하면 단추를 되돌리고 같은 글로 말한다.
   DOM 없는 판정은 `pure` 다(tests/test_phone_slot.py 가 node 로 잰다). */
(function(){
  if (typeof window === 'undefined' || window.wdSlot) return;
  var SEC = 'secretary', CHAT = 'chat', FIELD = 'field', KINDS = [SEC, CHAT, FIELD], WAIT = '나를 기다림', NEWS = '새 답';
  var NM = {secretary: '조수', chat: '대화', field: '지원'}, SAYS = {secretary: '조수', chat: '대화', field: '지원(기술지원)'};
  var IC = {secretary: 'room_service', chat: 'chat_bubble', field: 'support_agent'};
  var LOCK_KEY = 'chat.phone_slot', LOCK_SAY = '팀이 잠갔다 — 설정에서 보기';     /* `view.LOCK_SAY` 와 같다(tests/test_view_lock.py 가 잰다) */
  var LIST = {chat: /*app*/'/talk', field: /*app*/'/field'}, HOME = /*app*/'/secretary', ISSUES = /*app*/'/issues', SAVE = /*app*/'/talk/slot';
  var FROM = {chat: 'wd.talk.from', field: 'wd.field.from'}, SENT = 'wd.slot.sent', LIMIT_MS = 10000, LEAVE_MS = 300, SENT_MS = 15000;

  /* ── 순수 판정 ── */
  /* 앱 경로 → 그 자리의 어디인가: 목록 `list`, 대화 하나 `conv`, 그 밖 ''. 지원의 창은 보통 이슈 화면이라 주소로는 모른다 */
  function where(p, k){
    p = String(p || '');
    if (k === FIELD) return p === LIST.field ? 'list' : '';
    return p === LIST.chat ? 'list' : /^\/talk\/\d+(?:\/|$)/.test(p) ? 'conv' : '';
  }
  function n99(n){ return n > 99 ? '99+' : String(n); }
  /* 대화·지원일 때 단추가 말하는 것 — st {at, back} 과 표지 {wait, fresh}(대화)·{n, bad}(지원). bad 면 수 대신 문제 표지다(56px 단추에서 둘은 아이콘을 덮는다) */
  function look(k, st){
    var at = st.at || '', m = mark(k, st), nm = NM[k], news = !at && !!m.news, n = at ? 0 : m.n || 0;
    return {bn: news ? NEWS : nm, fill: !!at || news, on: !!at, cnt: n && !m.bad ? n99(n) : '', bad: !!(n && m.bad), cur: at === 'list',
            label: at === 'conv' ? nm + ' 목록' : at === 'list' ? '돌아가기 · ' + (st.back || '이슈') : SAYS[k] + (m.say ? ' — ' + m.say : '')};
  }
  /* 셋의 표지 — 단추와 고르개 줄이 같은 값을 쓴다. st {see, wait, fresh, n, bad} */
  function mark(k, st){
    if (k === SEC) return st.see > 0 ? {n: st.see, tone: 'see', say: '볼 것 ' + st.see} : {};
    if (k === CHAT) return st.wait > 0 ? {n: st.wait, say: WAIT + ' ' + st.wait} : st.fresh ? {news: true, say: NEWS} : {};
    return st.n > 0 ? {n: st.n, bad: st.bad || 0, say: '손댈 창 ' + st.n + (st.bad > 0 ? ' · 문제 ' + st.bad : '')} : {};
  }
  /* 고르개의 세 줄 — 차례는 늘 조수, 대화, 지원이다(판단 8) */
  function choices(k, st){
    return KINDS.map(function(x){ var m = mark(x, st); return {key: x, name: NM[x], ic: IC[x], n: m.n, tone: m.tone, bad: m.bad, news: m.news, say: m.say, on: x === k}; });
  }
  /* 대화·지원의 누름 — at 은 지금 자리, win 은 조수 창이 열렸나, since 는 목록을 연 지 몇 ms, picked 는 고르개에서 골랐나(보고 있으면 물러나지 않는다) */
  function press(at, win, since, picked){
    if (win) return at === 'list' || at && !picked ? {close: true} : {close: true, go: 'list'};
    if (at === 'list') return picked || since < K('again') ? {} : {go: 'back'};
    return {go: 'list'};
  }
  /* 서버 답의 자리 값을 받을까 — 저장하는 동안, 누르고 있는 동안, 저장보다 앞서 센 답이면 버린다 */
  function accept(b, st){ return !st.saving && !st.holding && !(b.at <= st.saved); }
  /* 맨 칸의 자리 값이 껍데기의 것보다 새것인가 — 저장 st {saved: 서버 시각, doneAt: 답 들은 때} 과 함께 떠난 화면은 저장 앞의 단추로 그려져 올 수 있다(실측).
     칸이 서버 답을 들었으면 그 답의 시각으로, 아직이면 그 문서가 뜨기 시작한 때로 가른다 */
  function newer(heard, born, st){ return heard ? heard > st.saved : born >= st.doneAt; }
  /* 앞 문서가 답을 못 듣고 떠난 저장 {k, t} — 이 문서가 이어받을 값, 없으면 ''. 서버가 이미 그 값으로 그렸으면 저장된 것이다 */
  function resume(sent, now, k){ return sent && NM[sent.k] && now - sent.t >= 0 && now - sent.t < SENT_MS && sent.k !== k ? sent.k : ''; }
  function K(n){ var f = window.esqFeel; return f && f.K[n] != null ? f.K[n] : {note: 4000, again: 600}[n]; }
  var pure = {look: look, where: where, press: press, choices: choices, accept: accept, newer: newer, resume: resume};
  window.wdSlotPure = pure;
  if (typeof document === 'undefined') return;

  var W = window, D = document, WDB = W.WD_BASE || '';
  var MQ = W.matchMedia ? matchMedia('(max-width:1179px) and (pointer:coarse)') : null;
  var good = '', saved = 0, doneAt = 0, heard = 0, saving = false, want = null, el0 = null, noteT = 0, shellSt = null, leaving = false, after = null;

  function phone(){ return !!(MQ && MQ.matches); }
  function btn(){ if (!el0 || !el0.isConnected) el0 = D.querySelector('a.secbtn[data-slot]'); return el0; }
  function kind(){ var b = btn(); return b ? b.getAttribute('data-slot') : SEC; }
  function shell(){ return !!(D.body && D.body.classList.contains('stage-shell')); }
  function here(){ var p = location.pathname; return WDB && p.indexOf(WDB) === 0 ? p.slice(WDB.length) || '/' : p; }
  /* 단계 껍데기의 칸 문서 — 단추가 감춰져 있고 저장은 껍데기 몫이다 */
  function pane(){ return !!(D.body && D.body.classList.contains('stage')); }
  function store(k, v){ try { if (v === undefined) return JSON.parse(sessionStorage.getItem(k) || 'null'); if (v) sessionStorage.setItem(k, JSON.stringify(v)); else sessionStorage.removeItem(k); } catch (e) { return null; } }
  function token(){ var e = D.querySelector('[data-token]'); return e ? e.getAttribute('data-token') : ''; }
  function nav(u){ location.href = W.__off ? W.__off(u) : u; }
  function readFrom(k){ var f = store(FROM[k]); return f && typeof f.url === 'string' && /^\/(?!\/)/.test(f.url) ? f : null; }
  /* 드로어 줄의 이름은 `span.dlb` 가 싼다(이슈 #20485) — 없으면(바깥 링크) 글 마디 */
  function nameOf(a){
    var l = a.querySelector('.dlb'), t = '';
    if (l) return l.textContent;
    Array.prototype.forEach.call(a.childNodes, function(n){ if (n.nodeType === 3) t += n.nodeValue; });
    return t;
  }
  /* 지금 화면 줄은 `div.ritem` 이 싼다(이슈 #20485 판단 29) — 줄을 옮기거나 그 뒤에 세울 때는 싸개가 자리다 */
  function seat(a){ return a.closest('.ritem') || a; }
  /* 지원 목록에서 연 창인가 — 창은 보통 이슈 화면이라 어디서 왔는지로 안다 */
  function fromField(){ try { var u = new URL(D.referrer); return u.origin === location.origin && u.pathname === WDB + LIST.field; } catch (e) { return false; } }
  /* 목록으로 떠나기 직전 — 돌아갈 주소와 이름, 연 때. 그 안의 화면에서 목록으로 옮길 때는 처음 들어온 곳을 둔다 */
  function from(k){
    var p = here(), on = D.querySelector('aside.drawer a.ditem.on'), t = '';
    if (where(p, k) || k === FIELD && fromField() && readFrom(k)) return;
    if (on) t = nameOf(on);
    store(FROM[k], {url: location.pathname + location.search + location.hash, t: Date.now(),
      name: W.wdSec ? W.wdSec.pure.fromName(p, t.trim()) : t.trim()});
  }
  /* 누르고 있거나 고르개가 섰다 — 그동안 온 답의 자리 값은 안 받는다 */
  function held(){ var n = W.wdNavPick; return !!n && (n.holding() || n.isOpen()); }
  function secOpen(){ var w = W.wdSecWin; return !!(w && w.isOpen && w.isOpen()); }

  /* ── 칠하기 ── */
  function attr(b, k, v){ if (v == null) b.removeAttribute(k); else if (b.getAttribute(k) !== v) b.setAttribute(k, v); }
  /* 단추를 k 꼴로 다시 짓는다 — `ui.sec_html()` 의 세 꼴과 같다. 표지는 감춘 채 서고 그 뒤에 주인이 칠한다 */
  function dress(b, k){
    var sec = k === SEC, ic = b.querySelector('.bi>.msr');
    attr(b, 'href', WDB + (sec ? HOME : LIST[k]));
    attr(b, 'data-slot', k);
    attr(b, 'data-sec', sec ? '' : null);
    attr(b, 'role', sec ? 'button' : null);
    attr(b, 'aria-pressed', sec ? 'false' : null);
    attr(b, 'aria-current', null);
    attr(b, 'aria-label', SAYS[k]);
    b.classList.remove('on');
    ic.textContent = IC[k];
    ic.classList.remove('msr--fill');
    b.querySelector('.bn').textContent = NM[k];
    count(b.querySelector('.cnt'), '', false);
    Array.prototype.forEach.call(b.querySelectorAll('.dot,.sx'), function(x){ x.hidden = true; });
  }
  /* 수 하나 또는 문제 표지 */
  function count(c, t, bad){
    if (c.classList.contains('bad') !== bad || !bad && c.textContent !== t) {
      c.classList.toggle('bad', bad);
      c.textContent = bad ? '' : t;
      if (bad) { var i = D.createElement('span'); i.className = 'msr msr--fill'; i.textContent = 'warning'; c.appendChild(i); }
    }
    c.hidden = !t && !bad;
  }
  /* 셋의 표지 값 — 조수는 조수 상태, 나머지는 메뉴 숫자가 센 것. 껍데기 문서에는 둘 다 없어 맨 칸에서 받은 것이다 */
  function marks(){
    var b, m;
    if (shell()) return shellSt || {};
    b = W.wdSec && W.wdSec.state(); m = W.wdMenuCnt && W.wdMenuCnt.marks ? W.wdMenuCnt.marks() : {};
    return {see: b && b.see > 0 ? b.see : 0, wait: m.wait, fresh: m.fresh, n: m.n, bad: m.bad};
  }
  function paint(){
    var b = btn(), k = kind(), m, f, v;
    if (!b || k === SEC) return;
    m = marks();
    if (!shell()) { f = readFrom(k); m.at = secOpen() ? '' : where(here(), k); m.back = f && f.name; }
    v = look(k, m);
    b.classList.toggle('on', v.on);
    b.querySelector('.bi>.msr').classList.toggle('msr--fill', v.fill);
    if (b.querySelector('.bn').textContent !== v.bn) b.querySelector('.bn').textContent = v.bn;
    count(b.querySelector('.cnt'), v.cnt, v.bad);
    attr(b, 'aria-label', v.label);
    attr(b, 'aria-current', v.cur ? 'page' : null);
  }
  /* 폰 메뉴 첫 단의 조수 줄(판단 15) — 조수가 끝 단추가 아닌 동안만. 「도구 모두」에 있던 줄은 그동안 옮겨 온 셈이라 자리를 비워 둔다 */
  var row = null, gone = null;
  function rows(){
    var dr = D.querySelector('aside.drawer'), on = kind() !== SEC && phone(), at, had, n;
    if (!dr || on === !!row) return;
    if (on) {
      had = dr.querySelector('a.ditem[href="' + WDB + HOME + '"]');
      at = dr.querySelector('a.ditem[href="' + WDB + LIST.chat + '"]') || dr.querySelector('a.ditem[href="' + WDB + ISSUES + '"]');
      if (!at || had && !had.classList.contains('tfold')) return;         /* 이미 보이는 줄이 있다 */
      n = D.createElement('a');
      n.className = at.className.replace(/\bon\b/, '').trim();
      n.setAttribute('href', WDB + HOME);
      n.innerHTML = '<span class="msr" aria-hidden="true">room_service</span> ';
      var nm = D.createElement('span'); nm.className = 'dlb'; nm.textContent = nm.title = had ? nameOf(had).trim() : NM[SEC];
      n.appendChild(nm);
      at = seat(at); row = n; at.parentNode.insertBefore(n, at.nextSibling);
      if (had) { had = seat(had); gone = {el: had, mark: D.createComment('조수')}; had.parentNode.replaceChild(gone.mark, had); }
    } else unrow();
    if (W.esqSheet && W.esqSheet.reread) W.esqSheet.reread();
  }
  function unrow(){
    row.remove(); row = null;
    if (gone) { gone.mark.parentNode.replaceChild(gone.el, gone.mark); gone = null; }
  }
  /* 드로어 줄을 통째 가는 동안(web/sheet.js `remenu`) 조수 줄을 걷었다가 새 줄 위에 다시 세운다 — 안 걷으면 갈린 줄과 함께 사라진 것을 서 있다고 안다 */
  function around(fn){ if (row) unrow(); fn(); rows(); }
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

  /* ── 알림 — 저장이 안 됐을 때만 ── */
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
  /* 팀이 잠갔나 — 문서 뿌리(`view.root_attrs`)가 알고, 저장이 409 로 거절당했으면 이 문서가 새로 읽을 때까지 그것도 안다 */
  var locked = false;
  function isLocked(){
    try { return locked || (' ' + (D.documentElement.getAttribute('data-team-lock') || '') + ' ').indexOf(' ' + LOCK_KEY + ' ') >= 0; } catch (e) { return locked; }
  }
  function failed(){
    var e = D.createElement('div'), old = D.querySelector('.slotnote');
    if (old) old.remove();
    clearTimeout(noteT);
    e.className = 'slotnote' + (lifted() ? ' up' : '');
    e.setAttribute('role', 'status');
    ['b', 'span'].forEach(function(t, i){ var x = D.createElement(t); x.textContent = ['끝 단추를 못 바꿨다', isLocked() ? LOCK_SAY : '연결을 확인하고 다시 고른다.'][i]; e.appendChild(x); });
    D.body.appendChild(e);
    noteT = setTimeout(function(){ e.remove(); }, K('note'));
  }

  /* ── 바꾸기 ── */
  function send(){
    var k = want, ctl = W.AbortController ? new AbortController() : null, to, o;
    want = null; saving = true;
    to = setTimeout(function(){ if (ctl) ctl.abort(); }, LIMIT_MS);
    o = {method: 'POST', credentials: 'same-origin', keepalive: true, body: new URLSearchParams({token: token(), value: k})};
    if (ctl) o.signal = ctl.signal;
    W.fetch(WDB + SAVE, o).then(function(r){ if (r.status === 409) locked = true; return r.ok ? r.json() : null; }).then(function(j){ done(j && j.ok ? j : null); }, function(){ done(null); });
    function done(j){
      clearTimeout(to);
      if (j) { good = k; saved = j.at || 0; doneAt = Date.now(); }
      if (want !== null && want !== good) { send(); return; }          /* 그사이 또 바꿨다 — 마지막 값이 남는다 */
      want = null; saving = false;
      if (!j && leaving) { flush(); return; }                            /* 떠나는 중이다 — 새 문서가 이어받아 되돌리고 말한다 */
      if (!shell()) store(SENT, null);
      flush();
      if (!j) { var back = kind() !== good; put(good, 0); frames(good, 0); if (back) { swap(); failed(); } return; }
      frames(good, saved);
    }
  }
  function flush(){ var f = after; after = null; if (f) f(); }
  function swap(){ var b = btn(); b.classList.remove('slot-sw'); void b.offsetWidth; b.classList.add('slot-sw'); }
  function change(k){
    if (!good) good = kind();
    want = k;
    if (!shell()) store(SENT, {k: k, t: Date.now()});
    var run = !saving;
    saving = true;                      /* 저장하는 동안 온 옛 답의 자리 값은 버린다 */
    put(k); frames(k, Infinity);
    swap();
    if (run) send();
  }
  function choose(k){
    if (k !== kind()) change(k);
    if (shell()) { if (W.wdStageShell && W.wdStageShell.slot) W.wdStageShell.slot(k); return; }
    if (k !== SEC) { tap(k, true); return; }
    var b = btn();
    if (b.classList.contains('on') || b.getAttribute('aria-pressed') === 'true') return;      /* 창이 열렸거나 조수 화면이다(web/secretary.js 가 칠했다) */
    b.dispatchEvent(new MouseEvent('click', {bubbles: true, cancelable: true, view: W, detail: 1}));      /* 손가락 누름처럼 — `click()` 의 detail 0 은 자판으로 읽힌다 */
  }
  function pick(held){
    var o = {anchor: btn(), label: '끝 단추에 둘 것', rows: choices(kind(), marks()), held: held, pick: choose};
    if (isLocked()) {                    /* 팀이 잠갔다 — 지금 줄 말고는 못 고른다(지금 것을 고르면 열기만 한다) */
      o.rows.forEach(function(r){ r.off = !r.on; });
      o.lock = {text: LOCK_SAY, href: WDB + '/settings?at=' + LOCK_KEY};
    }
    return !!W.wdNavPick && W.wdNavPick.open(o);
  }

  /* 길게 누르기와 바닥 띠, 뜬 뒤의 손짓은 web/navpick.js 몫이다 */
  if (W.wdNavPick) W.wdNavPick.hold({find: function(t){ return phone() ? t.closest('a.secbtn[data-slot]') : null; }, open: function(b, held){ pick(held); }});

  /* ── 대화·지원의 누름(보통 쪽) ── */
  /* 떠난다 — 저장 중이면 답을 잠깐 기다린다. 바로 떠나면 새 문서가 옛 단추로 그려졌다가 바뀐다 */
  function leave(u){
    if (!saving) { nav(u); return; }
    leaving = true;
    var t = setTimeout(function(){ after = null; nav(u); }, LEAVE_MS);
    after = function(){ clearTimeout(t); nav(u); };
  }
  function tap(k, picked){
    var f = readFrom(k), d = press(where(here(), k), secOpen(), f ? Date.now() - (f.t || 0) : Infinity, picked), ran = false;
    function go(){
      if (ran) return;
      ran = true; W.removeEventListener('popstate', go);
      if (d.go === 'back') leave(f ? f.url : WDB + ISSUES);
      else if (d.go) { from(k); leave(WDB + LIST[k]); }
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
    if (a === btn()) { if (kind() !== SEC) { e.preventDefault(); tap(kind()); } return; }
    if (a.target !== '_blank' && a.origin === location.origin) [CHAT, FIELD].forEach(function(k){ if (a.pathname === WDB + LIST[k]) from(k); });      /* 메뉴·빠른 액션으로 가도 돌아올 곳을 안다 */
  });
  D.addEventListener('keydown', function(e){
    if (e.key !== ' ' || e.defaultPrevented || e.repeat || !btn() || e.target !== btn() || kind() === SEC) return;
    e.preventDefault(); e.target.click();
  });

  /* 껍데기가 맨 칸의 값을 베낀다(web/stage.js `secSync`) — 자리 값은 저장하거나 누르는 동안엔 안 받고, 저장보다 앞서 그려진 칸이면
     거꾸로 그 칸에 넣어 준다. path 는 맨 칸의 앱 경로, back 은 아래 칸의 이름 */
  function mirror(w, path, back){
    var s = w && w.wdSlot;
    if (!s) return;
    if (!saving && !held() && s.kind() !== kind()) {
      if (newer(s.heard(), w.performance.timeOrigin, {saved: saved, doneAt: doneAt})) put(s.kind()); else s.put(kind(), saved);
    }
    shellSt = s.marks();
    if (D.querySelector('.slotnote')) D.querySelector('.slotnote').classList.toggle('up', lifted());      /* 알림이 선 뒤에 새 칸이 실렸다 */
    shellSt.at = w.wdSecWin && w.wdSecWin.isOpen() ? '' : where(path, kind()); shellSt.back = back;
    paint();
  }
  W.wdSlot = {kind: kind, put: put, paint: paint, marks: marks, mirror: mirror, around: around, heard: function(){ return heard; }, pure: pure};

  function ready(){
    if (!btn()) return;
    good = kind();
    if (phone() && !shell() && !pane()) { var k = resume(store(SENT), Date.now(), good); if (k) change(k); else store(SENT, null); }
    rows(); paint();
    if (W.wdMenuCnt) W.wdMenuCnt.paint();
    if (W.wdSec) W.wdSec.on(function(b){
      if (b && NM[b.slot] && accept(b, {saving: saving, holding: held(), saved: saved})) { heard = b.at; put(b.slot); }
      if (kind() !== SEC && W.wdMenuCnt) W.wdMenuCnt.paint();      /* 조수의 볼 것은 메뉴가 대신 말한다 */
    });
    W.addEventListener('wd:secwin', paint);
    W.addEventListener('pageshow', function(e){ if (e.persisted) leaving = false; });
  }
  if (D.readyState === 'loading') D.addEventListener('DOMContentLoaded', ready); else ready();
})();
