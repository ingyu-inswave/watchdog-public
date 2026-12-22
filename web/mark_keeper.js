/* 팀원의 화면 마킹이 담당자에게 간다(이슈 #20442) — `web/mark.js` 가 `GET /inbox/mark` 의 `to` 가 `keeper` 일 때 이 파일을 켠다
   (`mail = window.wdMarkKeeper.start(ctx)`). 고르고 굽고 적는 일은 작성자 콘솔과 같은 mark.js 가 하고(이슈 #20568 판 4), 여기에는 담은 뒤의
   일만 있다 — 「보낼 마크」 묶음의 알약·목록·10초 되돌리기·저절로 보내기·결과 알림.

   묶음은 콘솔 서버가 든다(`markbatch.py`). 화면은 조작하고(`POST /mark/op`) 다시 읽을(`GET /mark/batch`) 뿐이고, 유예 10초와 조용한 시간은
   서버가 센다. 담기(`POST /mark/add`)는 mark.js `post` 가 한다. 문구와 상태 여섯은 시안 `specs/2026-12-15-mark-keeper-20442-mockups` 그대로다.

   - 띠는 mark.js 의 `.markbar` 하나다. 이 파일은 띠의 글과 단추 이름(`bandText`), 그 안에 펴는 목록(`list`)을 내준다.
   - 누른 곳의 글은 입력칸의 값을 안 싣고 이름표만 싣는다(`excerpt`) — 팀원 모두가 본다. 작성자 갈래(mark.js `excerpt`)는 그대로다.
   - 보이는 탭에서만 다시 읽는다 — 쪽이 열릴 때, 탭이 다시 보일 때, 유예·보내는 중에는 1초마다, 기다림에는 `due` 에 한 번.
   - 사람 글은 `textContent` 로만 싣는다. 이 파일은 별도 창에 인라인으로 실리므로 닫는 태그 글자(`<` 와 `/`)를 쓰지 않는다.

   DOM 없는 조각은 `window.wdMarkKeeperPure` 로 낸다(tests/test_mark_keeper_js.py 가 node 로 잰다). */
(function(){
  'use strict';
  /* 손맛 값 — 판단표 7절. 유예·뺀 줄 10초, 보낸 뒤 알림 10초, 진동 10ms. 메모 칸이 열린 동안 20초마다 붙든다 */
  var GRACE = 10, NOTE = 10, BUZZ = 10, HOLD = 20000, MAX = 20;
  var STICKY = {refused: 1, inbox: 1};
  var WDB = window.WD_BASE || '';

  function first(t){ return String(t == null ? '' : t).split('\n')[0]; }
  function squash(t){ return String(t == null ? '' : t).replace(/\s+/g, ' ').trim(); }
  function cut(t){ t = squash(t); return t.length > 80 ? t.slice(0, 79) + '…' : t; }
  /* 까닭의 첫 문장 — 뒤 문장은 보내기 창에서 보낼 곳을 다시 고르는 사람의 말이다(markbatch 와 같은 자르기) */
  function sentence(t){ t = squash(t); var i = t.indexOf('. '); return i < 0 ? t : t.slice(0, i + 1); }

  /* ── 알림 고르기 — 자리는 하나다(판단 8). 유예와 보내는 중은 사람이 방금 누른 일이라 맨 앞(시안 noteHtml — 되돌리기를 가리지 않는다),
     다음이 서버가 든 알림(안 간 것이 먼저, 서버가 그 차례로 준다 — 안 간 것은 닫을 때까지, 간 것은 10초), 그다음이 「보낼 마크 N」 알약.
     고르는 중, 목록이 펴진 동안, 메모 칸이 열린 동안은 감춘다. 쓰는 마크가 있으면(`o.draft`) 그 표지가 알약 자리를 쓴다. `o.now` 는 서버 시각(초) ── */
  function said(nt){
    var i = nt.issue, at = i ? '#' + i : '', go = i ? {href: /*app*/'/issues/' + i, go: '이슈 열기'} : {};
    function out(cls, icon, title, sub, more){
      var r = {kind: nt.kind, id: nt.id, cls: cls, icon: icon, title: title, sub: sub, close: true}, k;
      for (k in go) r[k] = go[k];
      for (k in (more || {})) r[k] = more[k];
      return r;
    }
    if (nt.kind === 'sent') return out('ok', 'check_circle', at + ' 로 담당자에게 보냈다', '진행은 이 이슈에서 본다', {fill: true});
    /* 그림이 늦거나 서버가 그림만 안 받은 때는 화면 보내기(`web/screensend.js` piclate·picrefused)와 같은 말이다 */
    if (nt.kind === 'late') return out('warn', 'schedule', at + ' 로 글만 보냈다', '그림은 아직 못 올렸다. 팀 서버에 닿으면 저절로 붙는다.');
    if (nt.kind === 'picrefused') return out('warn', 'report_problem', at + ' 로 글만 보냈다', '팀 서버가 그림을 받지 않았다. 그림은 저절로 다시 가지 않는다.');
    if (nt.kind === 'queued') return out('warn', 'schedule', '아직 보내지 못했다', '내 콘솔의 ' + (at ? at + ' 에' : '이슈에') + ' 담아 두었다. 팀 서버에 닿으면 저절로 간다');
    if (nt.kind === 'refused') return out('bad', 'report_problem', '담당자에게 가지 않았다',
      sentence(nt.why) + (i ? ' 글과 그림은 내 콘솔의 ' + at + ' 에 남았고, 거기서 다시 올린다' : ''));
    if (nt.kind === 'inbox') return out('bad', 'report_problem', '담당자에게 가지 않았다', (sentence(nt.why) || '지금은 담당자가 없다.') + ' 마크 ' + nt.n + '개는 내 인박스에 담았다',
      nt.group ? {href: /*app*/'/inbox/' + nt.group, go: '인박스 열기'} : {href: /*app*/'/inbox', go: '인박스 열기'});
    return null;
  }
  function noteFor(b, o){
    o = o || {};
    if (!b || o.marking || o.open || o.box) return null;
    var now = o.now || 0, nt = b.note, n = b.n || 0;
    if (b.state === 'grace') return {kind: 'grace', icon: 'schedule_send', title: '마크 ' + n + '개를 담당자에게 보낸다', sub: GRACE + '초 뒤 간다. 화면을 옮겨도 간다',
      undo: true, left: Math.max(0, Math.round((b.due == null ? now : b.due) - now))};
    if (b.state === 'sending') return {kind: 'sending', icon: 'progress_activity', title: '보내는 중', sub: '다른 일을 해도 된다'};
    if (nt && (STICKY[nt.kind] || now - nt.at < NOTE)) { var s = said(nt); if (s) return s; }
    if (b.state === 'wait' && n && !o.draft) return {kind: 'wait', pill: true, icon: 'schedule_send', title: '보낼 마크 ' + n, sub: b.due_text ? b.due_text + ' 에 저절로 간다' : ''};
    return null;
  }

  /* ── 띠의 글과 단추(판단 3·9) — 쓰는 마크가 없을 때만 쓴다. 단추는 [동작, 글, 꼴, 잠김]. `o.marking` 고르는 중, `o.send` 화면 보내기 창이 있는
     문서, `o.touch` 끌기가 없는 폰. `list` 가 참이면 머리 글이 목록을 펴는 단추다 ── */
  function bandText(b, o){
    o = o || {}; b = b || {};
    var n = b.n || 0, has = (b.marks || []).length > 0, on = !!o.marking, full = !!b.full, t = {list: has, acts: [], foot: [['dropall', '모두 빼기', 'txt', !n]]};
    if (has) {
      t.head = '보낼 마크 ' + n;
      t.sub = !n ? GRACE + '초 안에 되돌릴 수 있다' : (full ? '한 번에 ' + capOf(b) + '까지다' : '') + (b.due_text ? (full ? ' · ' : '') + b.due_text + ' 에 저절로 간다' : '');
    } else { t.head = ''; t.sub = (o.touch ? '고칠 자리를 누르세요' : '눌러서 고르거나 끌어서 그린다') + ' — 그림은 팀원 모두가 본다'; }
    if (on) {
      t.acts.push(['whole', '화면 전체 고르기', '', full], n ? ['off', n + '개 보내고 끄기', 'pri', false] : ['off', '끄기', '', false]);
      if (o.send) t.foot.push(['tosend', '화면 보내기', 'txt', false]);
    } else t.acts.push(['on', '이어 찍기', '', full], n ? ['go', n + '개 보내기', 'pri', false] : ['shut', '닫기', '', false]);
    return t;
  }

  /* ── 메모 칸의 두 단추와 막힘 — `k` 는 이 마크가 실을 그림 수. 담은 것이 있으면 채운 단추가 수를 말하고, 담고 나면 묶음이 차는 마크면 더 찍는
     단추가 잠긴다. `jam` 은 지금은 못 담는 까닭이다. 쓰는 마크가 있으면 목록이 안 서니, 먼저 보내는 단추를 그 줄이 든다(`first`) ── */
  function roomOf(b){ return b.room == null ? MAX - (b.marks || []).filter(function(m){ return !m.gone && m.pic; }).length : b.room; }
  /* 무엇이 찼나 — 그림 자리가 남았는데 찼으면 마크 수다 */
  function capOf(b){ return b.full && roomOf(b) > 0 ? '마크 ' + MAX + '개' : '그림 ' + MAX + '장'; }
  function boxText(b, k){
    b = b || {}; k = k || 0;
    var n = b.n || 0, room = roomOf(b), t = {more: '담고 더 찍기', done: n ? '담당자에게 ' + (n + 1) + '개 보내기' : '담당자에게 보내기', full: n + 1 >= MAX || room - k <= 0, jam: '', first: ''};
    if (n && (b.full || k > room)) {
      if (b.state === 'grace') t.jam = '담은 마크 ' + n + '개를 보내는 중이다 — 다 가면 이 마크를 보낼 수 있다';
      else {
        t.jam = '한 번에 ' + capOf(b) + '까지다 — 담은 것을 먼저 보내' + (b.full ? '야 한다' : '거나, 이 마크의 그림을 ' + room + '장까지 줄인다');
        t.first = '담은 ' + n + '개 먼저 보내기';
      }
    }
    return t;
  }

  /* ── 누른 곳의 글 — 입력칸은 값이 아니라 이름표(aria-label·title·label)만, 칸을 품은 요소는 칸을 뺀 글. 아이콘 글자도 뺀다 ── */
  var CTRL = /^(INPUT|TEXTAREA|SELECT)$/, INNER = 'input,textarea,select,[contenteditable],.msr';
  function nameOf(el){
    var a = el.getAttribute && (el.getAttribute('aria-label') || el.getAttribute('title')), L = el.labels && el.labels[0];
    return a || (L ? L.innerText || L.textContent || '' : '');
  }
  function excerpt(el){
    if (!el) return '';
    var t, sel = el.tagName === 'OPTION' && el.closest && el.closest('select');       /* 펴진 고르기 칸은 줄(option)이 눌린다 */
    if (sel) el = sel;
    if (CTRL.test(el.tagName || '') || el.isContentEditable) return cut(nameOf(el));
    if (el.classList && el.classList.contains('msr')) t = '';
    else if (el.querySelector && el.querySelector(INNER)) {
      var c = el.cloneNode(true);
      [].forEach.call(c.querySelectorAll(INNER), function(x){ if (x.parentNode) x.parentNode.removeChild(x); });
      t = c.textContent;
    } else t = el.innerText;
    t = squash(t) || nameOf(el);
    if (!t && el.closest) { var up = el.closest('[aria-label],[title]'); if (up) t = up.getAttribute('aria-label') || up.getAttribute('title'); }     /* 아이콘만 있는 단추 */
    return cut(t);
  }

  window.wdMarkKeeperPure = {noteFor: noteFor, bandText: bandText, boxText: boxText, excerpt: excerpt, noteHref: noteHref};
  if (typeof document === 'undefined') return;

  /* ════════════════════════ 화면 ════════════════════════ */
  var D = document, C = null, B = null, got = 0, open = false, note = null, holding = false, T = {}, pics = {}, picV = 0;

  function h(tag, attrs){
    var e = D.createElement(tag), k, i, c;
    for (k in (attrs || {})) {
      if (attrs[k] == null || attrs[k] === false) continue;
      if (k === 'text') e.textContent = attrs[k];
      else if (k === 'cls') e.className = attrs[k];
      else e.setAttribute(k, attrs[k] === true ? '' : attrs[k]);
    }
    for (i = 2; i < arguments.length; i++) { c = arguments[i]; if (c == null || c === false) continue; e.appendChild(typeof c === 'string' ? D.createTextNode(c) : c); }
    return e;
  }
  /* 별도 창에는 아이콘 글꼴이 없어 글자만 쓴다 */
  function ic(n, fill){
    if (!n || C.float) return null;
    return h('span', {cls: 'msr' + (n === 'progress_activity' ? ' spin' : '') + (fill ? ' msr--fill' : ''), 'aria-hidden': 'true', text: n});
  }
  function btn(a, label, cls, attrs){
    var b = h('button', {type: 'button', cls: 'km-b' + (cls ? ' ' + cls : ''), 'data-a': a});
    for (var k in (attrs || {})) if (attrs[k] != null && attrs[k] !== false) b.setAttribute(k, attrs[k]);
    [].concat(label).forEach(function(x){ if (x) b.appendChild(typeof x === 'string' ? D.createTextNode(x) : x); });
    return b;
  }
  /* 아이콘 단추 — 별도 창은 아이콘 대신 이름 글자 */
  function ib(a, icon, name, attrs){
    var b = btn(a, C.float ? name.replace(/ \(.*\)$/, '') : ic(icon), C.float ? 'txt' : 'ib', attrs);
    b.setAttribute('aria-label', name); b.title = name;
    return b;
  }
  function vis(){ return D.visibilityState !== 'hidden'; }
  function now(){ return B ? B.now + (Date.now() - got) / 1000 : Date.now() / 1000; }
  function buzz(){ try { navigator.vibrate(BUZZ); } catch (e) {} }
  function listed(){ return open && !!B && B.marks.length > 0 && !C.using(); }

  /* ── 서버 ── */
  function json(r){ return r.json().then(function(j){ return {ok: r.ok, code: r.status, j: j || {}}; }, function(){ return {ok: false, code: r.status, j: {}}; }); }
  function read(){
    if (!vis()) return;
    fetch(WDB + '/mark/batch', {credentials: 'same-origin', cache: 'no-store', headers: {Accept: 'application/json'}})
      .then(function(r){ return r.ok ? r.json() : null; }).then(function(j){ if (j && j.state) apply(j); }, function(){ plan(); });
  }
  /* `keepalive` — 보내고 곧바로 화면을 옮겨도 그 조작은 간다. 사람이 누른 조작이 안 되면 까닭을 띠가 말한다 */
  function op(name, k, quiet){
    var body = 'token=' + encodeURIComponent(C.token) + '&op=' + encodeURIComponent(name) + '&key=' + encodeURIComponent(k || '');
    return fetch(WDB + '/mark/op', {method: 'POST', credentials: 'same-origin', keepalive: true, headers: {'Content-Type': 'application/x-www-form-urlencoded', Accept: 'application/json'}, body: body})
      .then(json, function(){ return {ok: false, j: {error: '콘솔에 닿지 않는다 — 다시 누른다'}}; })
      .then(function(x){ var b = x.ok ? x.j : x.j.batch; if (b && b.state) apply(b); if (!x.ok && !quiet && x.j.error) C.tell(x.j.error); return x; });
  }
  function apply(j){
    /* 나란히 보낸 조작의 답이 뒤바뀌어 오면 앞엣것을 버린다. 서버 시계가 뒤로 갔을 때 영영 안 읽지 않게 10초까지만 견준다 */
    if (B && j.now < B.now && B.now - j.now < 10) return;
    var was = B && B.state;
    B = j; got = Date.now();
    if (!B.marks.length) open = false;
    /* 때가 차서 저절로 갔으면 고르기도 끝낸다(판단 13) — 돌아왔을 때 첫 누름이 찍기가 되지 않게. 쓰는 마크에 자리를 더하는 중이면 둔다 */
    if (C.marking() && !C.using() && was === 'wait' && (j.state === 'sending' || (j.state === 'idle' && !j.marks.length))) C.quit();
    C.paint(); plan();
  }
  function plan(){
    clearTimeout(T.poll); clearTimeout(T.fade);
    if (!B || !vis()) return;
    if (B.state === 'grace' || B.state === 'sending') T.poll = setTimeout(read, 1000);
    else if (B.state === 'wait' && B.due != null) T.poll = setTimeout(read, Math.max(1000, (B.due - now()) * 1000 + 500));
    else if (B.marks.some(function(m){ return m.gone; })) T.poll = setTimeout(read, (GRACE + 1) * 1000);
    var nt = B.note;
    if (nt && !STICKY[nt.kind] && now() - nt.at < NOTE) T.fade = setTimeout(paint, (NOTE - (now() - nt.at)) * 1000 + 50);
  }
  /* 보내기 — 서버가 10초를 세고, 그동안 되돌리면 담은 채로 고르기가 켜진다(판단 7) */
  function send(quiet){ open = false; buzz(); return op('send', '', quiet); }
  function undo(){ return op('undo').then(function(x){ if (x.ok) C.pick(); }); }
  /* 메모 칸이 열린 동안은 저절로 안 보낸다(판단 12) — 서버에 20초마다 알린다. 가려진 탭의 칸은 붙들지 않는다: 열어 둔 채 잊은 칸이 담은 것을
     영영 막지 않게, 마지막 알림에서 조용한 시간이 지나면 간다 */
  function beat(){ clearTimeout(T.hold); if (!holding) return; op('hold', '', true); T.hold = setTimeout(beat, HOLD); }
  function hold(){
    var v = C.boxed() && vis();
    if (v === holding) return;
    holding = v;
    if (v) beat(); else { clearTimeout(T.hold); if (vis()) op('release', '', true); }
  }

  /* ── 그리기 ── */
  function picSrc(k){
    if (C.float) {          /* 리포트 창은 그림에 'self' 를 안 연다 — 받아서 blob: 로 보인다 */
      if (!pics[k]) { pics[k] = ''; fetch(WDB + '/mark/pic/' + k, {credentials: 'same-origin'}).then(function(r){ return r.ok ? r.blob() : null; })
        .then(function(b){ if (b) { pics[k] = URL.createObjectURL(b); picV++; C.paint(); } }, function(){}); }
      return pics[k];
    }
    return WDB + '/mark/pic/' + k;
  }
  function thumb(m){
    var src = m.pic ? picSrc(m.key) : '';
    return src ? h('span', {cls: 'km-th'}, h('img', {src: src, alt: ''})) : h('span', {cls: 'km-th no'}, ic('image'));
  }
  function rowOf(m){
    if (m.gone) return h('div', {cls: 'km-row gone'}, h('span', {cls: 'km-m', text: '마크를 뺐다'}), btn('undrop', '되돌리기', 'txt', {'data-k': m.key}));
    var many = m.places > 1 ? ' · 자리 ' + m.places + '곳 · 화면 ' + (m.screens || 1) + '곳' : '';
    return h('div', {cls: 'km-row'}, thumb(m),
      h('span', {cls: 'km-m'}, h('span', {cls: 'km-el', text: first(m.memo)}),
        h('span', {cls: 'km-el km-s', text: m.title + many + (m.whole ? ' · 화면 전체' : '') + (m.pic ? '' : ' · 그림 없음')})),
      ib('drop', 'delete_outline', '이 마크 빼기', {'data-k': m.key}));
  }
  function list(foot){
    var e = h('div', {cls: 'km-list', id: 'km-list'}), f = h('div', {cls: 'km-foot'});
    B.marks.forEach(function(m){ e.appendChild(rowOf(m)); });
    /* 「화면 보내기」는 web/screensend.js 의 입구(`data-ss-open`)가 연다 — 고르기만 끄고 담은 것은 남는다 */
    foot.forEach(function(a){ f.appendChild(a[0] === 'tosend' ? h('button', {type: 'button', cls: 'km-b ' + a[2], 'data-ss-open': '.topsend', text: a[1]}) : btn(a[0], a[1], a[2], {disabled: a[3]})); });
    e.appendChild(f);
    return e;
  }
  /* 띠가 쓸 것 — 쓰는 마크가 없고, 고르는 중이거나 목록이 펴졌을 때 */
  function band(o){
    if (C.using() || !(o.marking || listed())) return null;
    var t = bandText(B, o);
    t.open = listed(); t.sig = JSON.stringify([t.open, picV, !!(B && B.full), t.open ? B.marks : 0]);
    t.el = t.open ? function(){ return list(t.foot); } : null;
    return t;
  }
  /* 알림의 `href` 는 콘솔 안 길이다 — 콘솔 접두는 그리는 자리에서 한 번만 붙인다 */
  function noteHref(x){ return WDB + x.href; }
  function noteEl(x){
    if (x.pill) {
      var p = h('button', {type: 'button', cls: 'markui km-note pill', 'data-a': 'list', 'aria-expanded': 'false', 'aria-label': x.title + (x.sub ? ' — ' + x.sub : '') + ' — 목록 펴기'},
        ic(x.icon), h('span', {text: x.title}), x.sub ? h('span', {cls: 'km-s', text: x.sub}) : null);
      return p;
    }
    var e = h('div', {cls: 'markui km-note' + (x.cls ? ' ' + x.cls : ''), role: 'status'}, ic(x.icon, x.fill),
      h('span', {cls: 'km-m'}, h('b', {text: x.title}), h('span', {cls: 'km-s', text: x.sub})));
    if (x.undo) {
      e.appendChild(btn('undo', '되돌리기', 'txt'));
      var bar = h('span', {cls: 'km-bar'}); bar.style.animationDuration = x.left + 's'; bar.style.transform = 'scaleX(' + Math.min(1, x.left / GRACE) + ')';
      e.appendChild(bar);
    }
    if (x.href) e.appendChild(h('a', {cls: 'km-b txt', href: noteHref(x), text: x.go}));
    if (x.close) e.appendChild(ib('hush', 'close', '닫기', {'data-k': x.id}));
    return e;
  }
  /* 대화 화면은 작성 줄 위에, 표지나 띠가 서 있으면 그 위에 선다 */
  function lift(e){
    var f = D.querySelector('#sessionchat.talk .sc-form'), H = window.innerHeight;
    e.style.bottom = f && f.offsetParent ? Math.max(8, H - f.getBoundingClientRect().top + 8) + 'px' : '';
    [C.chip(), C.bar()].forEach(function(o){
      if (!o) return;
      var a = e.getBoundingClientRect(), b = o.getBoundingClientRect();
      if (a.left < b.right && a.right > b.left && a.top < b.bottom + 8 && a.bottom > b.top - 8) e.style.bottom = H - b.top + 8 + 'px';
    });
  }
  /* 알림 겸 알약 — 패널(nochrome) 문서와 나란히 보기의 뒤 칸에는 안 띄운다. mark.js 가 표지와 띠를 다 그린 뒤 부른다 */
  function paint(){
    if (!C || !B) return;
    hold();
    var x = C.nochrome || !C.front() ? null : noteFor(B, {marking: C.marking(), open: listed(), box: C.boxed(), draft: C.using(), now: now()});
    if (!x) { if (note) { note.remove(); note = null; } return; }
    var sig = JSON.stringify(x);
    if (!note || note.getAttribute('data-sig') !== sig) {
      var keep = note && note.getAttribute('data-kind') === x.kind && !x.undo, fresh = noteEl(x);
      if (!keep) fresh.classList.add('km-in');
      fresh.setAttribute('data-sig', sig); fresh.setAttribute('data-kind', x.kind);
      if (note) note.replaceWith(fresh); else D.body.appendChild(fresh);
      note = fresh;
    }
    lift(note);
  }
  function show(v){ open = v; C.paint(); if (C.bar()) C.focusBand('list'); else if (note) note.focus(); }

  var ACT = {
    list: function(){ show(!open); },
    drop: function(b){ op('drop', b.getAttribute('data-k')); }, undrop: function(b){ op('undrop', b.getAttribute('data-k')); }, dropall: function(){ op('dropall'); },
    undo: undo, hush: function(b){ op('hush', b.getAttribute('data-k')); }
  };
  function wire(){
    D.addEventListener('click', function(e){
      var t = e.target, a = t.closest && t.closest('.km-list [data-a], .km-note [data-a], .km-note.pill');
      if (a) { e.preventDefault(); e.stopPropagation(); if (!a.disabled) ACT[a.getAttribute('data-a')](a); return; }
      if (open && t.closest && t.closest('[data-ss-open]')) { open = false; C.paint(); }          /* 화면 보내기 창이 목록 밑에 깔리지 않게 */
    }, true);
    D.addEventListener('visibilitychange', function(){ if (vis()) read(); else { clearTimeout(T.poll); clearTimeout(T.fade); paint(); } });
    window.addEventListener('focus', paint);
  }

  window.wdMarkKeeper = {
    /* ctx — mark.js 가 넘긴다: token·float·nochrome·batch 와, 부르면 답하는 marking(고르는 중)·using(쓰는 마크가 있다)·boxed(메모 칸이 보인다)·front(앞
       칸이다)·chip·bar, 시키는 pick(고르기 켜기)·quit(보내지 않고 고르기 끝내기)·paint·tell·focusBand */
    start: function(ctx){
      var first0 = !C;
      C = ctx;
      if (first0) wire();
      if (ctx.batch && ctx.batch.state) { B = ctx.batch; got = Date.now(); plan(); } else read();
      return {excerpt: excerpt, apply: apply, read: read, send: send, undo: undo, band: band, paint: paint,
        n: function(){ return B ? B.n : 0; }, full: function(){ return !!(B && B.full); }, cap: function(){ return capOf(B || {}); }, graced: function(){ return !!B && B.state === 'grace'; },
        box: function(k){ return boxText(B, k); }, listed: listed, show: show, fold: function(){ open = false; C.paint(); }};
    },
    status: function(){ return B; }
  };
})();
