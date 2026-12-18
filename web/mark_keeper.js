/* 팀원의 화면 마킹이 담당자에게 간다(이슈 #20442) — `web/mark.js` 가 `GET /inbox/mark` 의 `to` 가 `keeper` 일 때 이 갈래에 띠·상자·알약을
   넘긴다(`window.wdMarkKeeper.start`). 그 밖의 콘솔은 mark.js 의 지금 갈래 그대로다.

   묶음은 콘솔 서버가 든다(`markbatch.py`). 화면은 담고(`POST /mark/add`) 조작하고(`POST /mark/op`) 다시 읽을(`GET /mark/batch`) 뿐이고, 유예
   10초와 조용한 시간은 서버가 센다. 문구·단추 차례·상태 여섯은 시안 `specs/2026-12-15-mark-keeper-20442-mockups/src/app.js` 그대로다.

   - 화면은 자리를 누른 순간에 굽는다 — `wdBake` 는 부르는 줄에서 화면을 다 읽으므로 상자를 그리기 전에 부른다. 찍은 자리는 구운 그림 위에
     canvas 로 두 겹 테두리를 그려 넣고, 좌표는 그림/창 비로 옮긴다(`ring`).
   - 셸의 틀(탭 줄·메뉴·상태 표시줄)을 찍으면 셸 문서를 한 장 더 구워 그 칸 자리에 칸 그림을 얹는다(`joined`, 이슈 #20485). 셸을 못 구우면 칸
     그림만 가고 테두리는 안 그린다 — 자리는 제목 끝 「 · 왼쪽 메뉴」와 선택자가 말한다.
   - 누른 곳의 글은 입력칸의 값을 안 싣고 이름표만 싣는다(`excerpt`). 지금 갈래(mark.js `excerpt`)는 그대로다.
   - 보이는 탭에서만 다시 읽는다 — 쪽이 열릴 때, 탭이 다시 보일 때, 유예·보내는 중에는 1초마다, 기다림에는 `due` 에 한 번.
   - 사람 글은 `textContent` 로만 싣는다. 이 파일은 별도 창에 인라인으로 실리므로 닫는 태그 글자(`<` 와 `/`)를 쓰지 않는다.

   DOM 없는 조각은 `window.wdMarkKeeperPure` 로 낸다(tests/test_mark_keeper_js.py 가 node 로 잰다). */
(function(){
  'use strict';
  /* 손맛 값 — 판단표 7절. 유예·뺀 줄 10초, 보낸 뒤 알림 10초, 진동 10ms. 상자가 열린 동안 20초마다 붙든다.
     둘째 누름 막기 600ms 는 공용 손맛 모듈 `esqFeel.K.again`(web/feel.js) — 모듈이 없는 문서·node 시험에서만 같은 값으로 */
  var GRACE = 10, NOTE = 10, BUZZ = 10, HOLD = 20000, MAX = 20, SHOT = 5000;
  function againMs(){ var f = typeof window !== 'undefined' && window.esqFeel; return f ? f.K.again : 600; }
  var STICKY = {refused: 1, inbox: 1};
  var WDB = window.WD_BASE || '';

  function first(t){ return String(t == null ? '' : t).split('\n')[0]; }
  function squash(t){ return String(t == null ? '' : t).replace(/\s+/g, ' ').trim(); }
  function cut(t){ t = squash(t); return t.length > 80 ? t.slice(0, 79) + '…' : t; }
  /* 까닭의 첫 문장 — 뒤 문장은 보내기 창에서 보낼 곳을 다시 고르는 사람의 말이다(markbatch 와 같은 자르기) */
  function sentence(t){ t = squash(t); var i = t.indexOf('. '); return i < 0 ? t : t.slice(0, i + 1); }

  /* ── 알림 고르기 — 자리는 하나다(판단 8). 유예와 보내는 중은 사람이 방금 누른 일이라 맨 앞(시안 noteHtml — 되돌리기를 가리지 않는다),
     다음이 서버가 든 알림(안 간 것이 먼저, 서버가 그 차례로 준다 — 안 간 것은 닫을 때까지, 간 것은 10초), 그다음이 「보낼 마크 N」 알약.
     마킹 중, 목록이 펴진 동안, 상자가 열린 동안은 감춘다. `o.now` 는 서버 시각(초) ── */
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
    if (b.state === 'wait' && n) return {kind: 'wait', pill: true, icon: 'schedule_send', title: '보낼 마크 ' + n, sub: b.due_text ? b.due_text + ' 에 저절로 간다' : ''};
    return null;
  }

  /* ── 띠의 줄 글과 단추(판단 3·9·11) — [동작, 글, 꼴, 잠김]. `o.marking` 켜짐, `o.send` 화면 보내기 창이 있는 문서 ── */
  function bandText(b, o){
    o = o || {}; b = b || {};
    var n = b.n || 0, has = (b.marks || []).length, on = !!o.marking, full = !!b.full, t, acts = [], foot = [['dropall', '모두 빼기', 'txt', !n]];
    if (has) t = {head: '보낼 마크 ' + n, list: true,
      sub: !n ? GRACE + '초 안에 되돌릴 수 있다' : full ? '한 번에 ' + MAX + '곳까지다' + (b.due_text ? ' · ' + b.due_text + ' 에 저절로 간다' : '')
        : b.due_text ? b.due_text + ' 에 저절로 간다' : ''};
    else t = {head: '고칠 자리를 누르세요', sub: '그림은 팀원 모두가 본다', who: true};
    if (on) {
      acts.push(['whole', '화면 전체', '', full]);
      if (n) acts.push(['off', n + '개 보내고 끄기', 'pri', false]);
      else { if (!has && o.send) acts.push(['tosend', '화면 보내기', '', false]); acts.push(['off', '끄기', '', false]); }
      if (o.send) foot.push(['tosend', '화면 보내기', 'txt', false]);
      foot.push(['away', '다른 화면에서 더 찍기', 'txt', !n]);
    } else {
      acts.push(['on', '이어 찍기', '', full]);
      acts.push(n ? ['off', n + '개 보내기', 'pri', false] : ['shut', '닫기', '', false]);
    }
    t.acts = acts; t.foot = foot;
    return t;
  }
  /* 메모 상자의 두 단추 — 담은 것이 있으면 채운 단추가 수를 말한다. 스무 번째를 담으면 더 찍는 단추가 잠긴다 */
  function boxText(n){
    return {more: '담고 더 찍기', done: n ? '담당자에게 ' + (n + 1) + '개 보내기' : '담당자에게 보내기', full: n + 1 >= MAX};
  }

  /* ── 누른 곳의 글 — 입력칸은 값이 아니라 이름표(aria-label·title·label)만, 칸을 품은 요소는 칸을 뺀 글. 아이콘 글자도 뺀다 ── */
  var CTRL = /^(INPUT|TEXTAREA|SELECT)$/, INNER = 'input,textarea,select,[contenteditable],.msr';
  function nameOf(el){
    var a = el.getAttribute && (el.getAttribute('aria-label') || el.getAttribute('title')), L = el.labels && el.labels[0];
    return a || (L ? L.innerText || L.textContent || '' : '');
  }
  function excerpt(el){
    if (!el) return '';
    if (CTRL.test(el.tagName || '') || el.isContentEditable) return cut(nameOf(el));
    var t;
    if (el.querySelector && el.querySelector(INNER)) {
      var c = el.cloneNode(true);
      [].forEach.call(c.querySelectorAll(INNER), function(x){ x.parentNode.removeChild(x); });
      t = c.textContent;
    } else t = el.innerText;
    return cut(squash(t) || nameOf(el));
  }

  /* ── 테두리 — 자리에서 4px 밖, 바탕색 6px 위에 강조색 3px. 그림은 기기 배율만큼 크니 창 좌표를 그림/창 비로 옮긴다 ── */
  function ring(r, iw, ih, vw, vh){
    var kx = iw / vw, ky = ih / vh;
    return {x: (r.x - 4) * kx, y: (r.y - 4) * ky, w: (r.w + 8) * kx, h: (r.h + 8) * ky, outer: 6 * kx, inner: 3 * kx};
  }
  /* 마크 열쇠 — 서버가 받는 꼴 [a-z0-9]{8,40}. 같은 열쇠가 두 번 가면 한 마크다(다시 누름이 둘을 만들지 않는다) */
  function key(now, rnd){
    var k = (Math.floor(now).toString(36) + Math.floor(rnd * 2821109907456).toString(36) + 'mk000000').replace(/[^a-z0-9]/g, '');
    return k.slice(0, 40);
  }

  /* 담기 누름을 받나 — 둘째 누름 막기는 같은 상자의 둘째 누름만 막는다. 앞 상자를 담은 직후 새 상자에 글을 쓰고 바로 누른 첫 누름은 받는다
     (전역 시각으로 막으면 그 누름이 말없이 사라진다). `bx.go` 는 그 상자를 마지막으로 누른 때 */
  function pressOk(bx, t, again){ return !!bx && !bx.busy && !(bx.go && t - bx.go < again); }

  window.wdMarkKeeperPure = {noteFor: noteFor, bandText: bandText, boxText: boxText, excerpt: excerpt, ring: ring, key: key, pressOk: pressOk, noteHref: noteHref};
  if (typeof document === 'undefined') return;

  /* ════════════════════════ 화면 ════════════════════════ */
  var D = document, R = D.documentElement;
  var NONCE = (D.currentScript && D.currentScript.nonce) || '';
  var C = null, B = null, got = 0, on = false, open = false, box = null, hl = null, band = null, note = null, view = null;
  var T = {}, pics = {}, flash = '', bakeP = null, seen = '';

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
  function marking(v){
    R.classList.toggle('marking', v); if (C.face) C.face(v);
    C.far.set(v ? {pick: openBox, esc: esc, busy: function(){ return !!box; }} : null);
  }
  /* 나란히 보기에서는 앞 칸에만 알림을 띄운다 */
  function front(){
    try { var F = window.frameElement, P = parent.wdDesk; return !(F && P && P.front && F.getAttribute('data-id') !== String(P.front())); } catch (e) { return true; }
  }

  /* ── 서버 ── */
  function json(r){ return r.json().then(function(j){ return {ok: r.ok, code: r.status, j: j || {}}; }, function(){ return {ok: false, code: r.status, j: {}}; }); }
  function read(){
    if (!vis()) return;
    fetch(WDB + '/mark/batch', {credentials: 'same-origin', cache: 'no-store', headers: {Accept: 'application/json'}})
      .then(function(r){ return r.ok ? r.json() : null; }).then(function(j){ if (j && j.state) apply(j); }, function(){ plan(); });
  }
  function op(name, k){
    var body = 'token=' + encodeURIComponent(C.token) + '&op=' + encodeURIComponent(name) + '&key=' + encodeURIComponent(k || '');
    return fetch(WDB + '/mark/op', {method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/x-www-form-urlencoded', Accept: 'application/json'}, body: body})
      .then(json).then(function(x){ var b = x.ok ? x.j : x.j.batch; if (b && b.state) apply(b); return x; }, function(){ return {ok: false, j: {}}; });
  }
  function apply(j){
    var was = B && B.state;
    B = j; got = Date.now();
    /* 5분이 차서 저절로 갔으면 마킹도 꺼진다(판단 13) — 돌아왔을 때 첫 누름이 찍기가 되지 않게. 상자를 쓰는 동안은 서버가 안 보낸다 */
    if (on && !box && was === 'wait' && (j.state === 'sending' || (j.state === 'idle' && !j.marks.length))) stop();
    paint(); plan();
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

  /* 굽기 자산이 없는 문서(패널·별도 창)는 같은 굽기 자산을 받아 싣는다. 리포트 창은 nonce 하나만 열려 있어 글로 받아 그 nonce 로 싣는다 */
  function need(){
    if (window.wdBake) return Promise.resolve();
    if (!bakeP) bakeP = fetch(WDB + (window.wdBakeUrl || ''), {credentials: 'same-origin'})
      .then(function(r){ if (!r.ok) throw new Error(r.status); return r.text(); })
      .then(function(t){ var s = D.createElement('script'); if (NONCE) s.nonce = NONCE; s.textContent = t; (D.head || R).appendChild(s); if (!window.wdBake) throw new Error('bake'); })
      .catch(function(e){ bakeP = null; throw e; });
    return bakeP;
  }
  /* 셸 창에도 굽기를 싣는다 — 셸의 틀은 셸 문서 안에서만 읽힌다. 못 실으면 칸 그림만 간다 */
  function needFar(){
    var w = C.far.win(), s;
    if (!w || w.wdBake || w.document.querySelector('script[data-mk-bake]')) return;
    s = w.document.createElement('script'); s.src = WDB + (window.wdBakeUrl || ''); s.setAttribute('data-mk-bake', ''); w.document.head.appendChild(s);
  }

  /* ── 켜고 끄기 — 끄기는 보내기다(결정 20442.1). 「다른 화면에서 더 찍기」와 「화면 보내기」는 끄되 안 보낸다 ── */
  function start(){
    if (B && B.state === 'grace') { undo(); return; }
    on = true; open = false; marking(true); need().catch(function(){}); needFar();
    paint();
    var w = band && band.querySelector('[data-a=whole]');
    if (w) w.focus();
  }
  function stop(){ on = false; open = false; unplace(); marking(false); }
  function off(){
    if (box) { cancel(); return; }
    stop();
    if (B && B.n) { op('send'); buzz(); }
    paint();
  }
  function away(){ if (box) closeBox(true); stop(); paint(); }
  function undo(){ op('undo').then(function(x){ if (x.ok) { on = true; marking(true); paint(); } }); }
  function toggle(){ if (box) cancel(); else if (B && B.state === 'grace') undo(); else if (on) off(); else start(); }
  function toSend(){
    hideView(); away();          /* 크게 보기·상자·띠를 다 걷고 연다 — 창(78)이 그 밑에 깔리지 않게 */
    var t = D.querySelector('.topsend');
    if (window.wdScreenSend && t) window.wdScreenSend.open(t);
  }

  /* ── 그리기 ── */
  function place(r){
    if (!hl) { hl = h('div', {cls: 'markui markhl'}); D.body.appendChild(hl); }
    hl.style.left = r.left + 'px'; hl.style.top = r.top + 'px'; hl.style.width = r.width + 'px'; hl.style.height = r.height + 'px'; hl.style.display = 'block';
  }
  function unplace(){ if (hl) hl.style.display = 'none'; }
  function picSrc(k){
    if (C.float) {          /* 리포트 창은 그림에 'self' 를 안 연다 — 받아서 blob: 로 보인다 */
      if (!pics[k]) { pics[k] = ''; fetch(WDB + '/mark/pic/' + k, {credentials: 'same-origin'}).then(function(r){ return r.ok ? r.blob() : null; })
        .then(function(b){ if (b) { pics[k] = URL.createObjectURL(b); seen = ''; paint(); } }, function(){}); }
      return pics[k];
    }
    return WDB + '/mark/pic/' + k;
  }
  function thumb(m){
    var src = m.pic && !m.nopic ? picSrc(m.key) : '';
    return src ? h('span', {cls: 'km-th'}, h('img', {src: src, alt: ''})) : h('span', {cls: 'km-th no'}, ic('image'));
  }
  function rowOf(m){
    if (m.gone) return h('div', {cls: 'km-row gone'}, h('span', {cls: 'km-m', text: '마크를 뺐다'}), btn('undrop', '되돌리기', 'txt', {'data-k': m.key}));
    return h('div', {cls: 'km-row'}, thumb(m),
      h('span', {cls: 'km-m'}, h('span', {cls: 'km-el', text: first(m.memo)}),
        h('span', {cls: 'km-el km-s', text: m.title + (m.whole ? ' · 화면 전체' : '') + (m.nopic ? ' · 그림 없음' : '')})),
      ib('drop', 'delete_outline', '이 마크 빼기', {'data-k': m.key}));
  }
  function bandEl(){
    var t = bandText(B, {marking: on, send: !!C.send}), kids = [], i;
    if (open && B.marks.length) {
      var list = h('div', {cls: 'km-list', id: 'km-list'});
      B.marks.forEach(function(m){ list.appendChild(rowOf(m)); });
      var foot = h('div', {cls: 'km-foot'});
      t.foot.forEach(function(a){ foot.appendChild(btn(a[0], a[1], a[2], {disabled: a[3]})); });
      list.appendChild(foot); kids.push(list);
    }
    var head = t.list ? btn('list', ['보낼 마크 ' + B.n, ic(open ? 'expand_more' : 'expand_less')], 'bare km-n', {'aria-expanded': String(open), 'aria-controls': 'km-list'})
      : h('b', {text: t.head});
    var sub = flash ? h('span', {cls: 'km-s', role: 'status', text: flash})
      : t.who ? h('span', {cls: 'km-s km-who'}, ic('group'), t.sub) : h('span', {cls: 'km-s', text: t.sub});
    var acts = h('div', {cls: 'km-acts'});
    for (i = 0; i < t.acts.length; i++) acts.appendChild(btn(t.acts[i][0], t.acts[i][1], (t.acts[i][2] ? t.acts[i][2] + ' ' : '') + 'grow', {disabled: t.acts[i][3]}));
    kids.push(h('div', {cls: 'km-r'}, h('div', {cls: 'km-t'}, head, sub), acts));
    return kids;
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
  /* 대화 화면은 작성 줄 위에 띠가 선다 */
  function lift(e){
    var f = D.querySelector('#sessionchat.talk .sc-form');
    e.style.bottom = f && f.offsetParent ? Math.max(8, innerHeight - f.getBoundingClientRect().top + 8) + 'px' : '';
  }
  function paint(){
    if (!C || !B) return;
    var want = (on || open) && !box && !C.gone;
    var sig = want ? JSON.stringify([on, open, flash, B.n, B.full, B.due_text, B.marks, !!C.send]) : '';
    if (!want) { if (band) { band.remove(); band = null; } }
    else if (!band || sig !== seen) {
      var fa = D.activeElement, fk = band && band.contains(fa) ? [fa.getAttribute('data-a'), fa.getAttribute('data-k')] : null;
      if (!band) { band = h('div', {cls: 'markui km-band km-in', role: 'region', 'aria-label': '화면 마킹'}); D.body.insertBefore(band, D.body.firstChild); }  /* 문서 맨 앞 — 띠에서 Tab 하면 화면의 첫 링크다 */
      band.classList.toggle('open', open && B.marks.length > 0); band.classList.toggle('off', !on);
      band.textContent = ''; bandEl().forEach(function(k){ band.appendChild(k); });
      if (fk) { var b = band.querySelector('[data-a="' + fk[0] + '"]' + (fk[1] ? '[data-k="' + fk[1] + '"]' : '')) || band.querySelector('[data-a=list]'); if (b) b.focus(); }
      lift(band);
    }
    seen = sig;
    /* 알림 겸 알약 — 패널(nochrome) 문서와 나란히 보기의 뒤 칸에는 안 띄운다 */
    var x = C.nochrome || !front() ? null : noteFor(B, {marking: on, open: open, box: !!box, now: now()});
    var nsig = x ? JSON.stringify(x) : '';
    if (!x) { if (note) { note.remove(); note = null; } }
    else if (!note || note.getAttribute('data-sig') !== nsig) {
      var keep = note && note.getAttribute('data-kind') === x.kind && !x.undo, fresh = noteEl(x);
      if (!keep) fresh.classList.add('km-in');
      fresh.setAttribute('data-sig', nsig); fresh.setAttribute('data-kind', x.kind);
      if (note) note.replaceWith(fresh); else D.body.appendChild(fresh);
      note = fresh; lift(note);
    }
  }
  function say(t){ flash = t; paint(); clearTimeout(T.say); T.say = setTimeout(function(){ flash = ''; paint(); }, 6000); }

  /* ── 메모 상자 ── */
  /* 찍은 자리를 그림에 그려 넣는다 — 바탕색 6px 위에 강조색 3px */
  function col(name, dflt){
    var v = C.float ? getComputedStyle(box ? box.el : D.body).getPropertyValue('--mk-' + name) : getComputedStyle(R).getPropertyValue('--' + name);
    return (v || '').trim() || dflt;
  }
  function load(b){
    return new Promise(function(ok, no){
      var u = URL.createObjectURL(b), im = new Image();
      im.onload = function(){ URL.revokeObjectURL(u); ok(im); }; im.onerror = function(){ URL.revokeObjectURL(u); no(new Error('img')); };
      im.src = u;
    });
  }
  /* 셸 그림 위 칸 자리에 칸 그림을 얹는다 → 한 장. `f` 는 칸 틀의 셸 좌표, `vw` 는 셸 창 폭 */
  function joined(a, o, f, vw, cv){
    return Promise.all([load(a.blob), load(o.blob)]).then(function(p){
      var c = D.createElement('canvas'), g, k = p[0].naturalWidth / vw;
      c.width = p[0].naturalWidth; c.height = p[0].naturalHeight; g = c.getContext('2d');
      g.drawImage(p[0], 0, 0); g.drawImage(p[1], f.left * k, f.top * k, f.width * k, f.height * k);
      /* 칸 위에 얹힌 셸의 층(덮개 메뉴·빠른 액션)은 셸 그림에서 도로 얹는다 */
      cv.forEach(function(r){ g.drawImage(p[0], r.left * k, r.top * k, r.width * k, r.height * k, r.left * k, r.top * k, r.width * k, r.height * k); });
      return new Promise(function(ok, no){ c.toBlob(function(b){ if (b) ok({blob: b, masked: (a.masked || 0) + (o.masked || 0)}); else no(new Error('jpeg')); }, 'image/jpeg', 0.92); });
    });
  }
  function ringed(o, r, vw, vh){
    return new Promise(function(ok, no){
      var f = new FileReader();
      f.onerror = no;
      f.onload = function(){
        var im = new Image();
        im.onerror = no;
        im.onload = function(){
          var c = D.createElement('canvas'), g, q;
          c.width = im.naturalWidth; c.height = im.naturalHeight; g = c.getContext('2d'); g.drawImage(im, 0, 0);
          if (r) {
            q = ring({x: r.left, y: r.top, w: r.width, h: r.height}, c.width, c.height, vw, vh);
            [[q.outer, col('surface', '#fff')], [q.inner, col('accent', '#0b63ce')]].forEach(function(s){ g.lineWidth = s[0]; g.strokeStyle = s[1]; g.strokeRect(q.x, q.y, q.w, q.h); });
          }
          c.toBlob(function(b){ if (b) ok({blob: b, url: c.toDataURL('image/jpeg', 0.85), masked: o.masked || 0, w: c.width, h: c.height}); else no(new Error('jpeg')); }, 'image/jpeg', 0.85);
        };
        im.src = f.result;
      };
      f.readAsDataURL(o.blob);
    });
  }
  /* 화면을 굽는다 — 이 줄에서 화면을 다 읽는다(상자를 그리기 전). 굽기 상한(5초) 안에 안 오면 그림 없이 간다 */
  function shoot(r, vw, vh, shell){
    var job, w = shell && C.far.win(), f = w && C.far.frame(), cv = w ? C.far.covers() : [], top;
    if (w) { try { top = w.wdBake(); } catch (e) { top = Promise.reject(e); } top.catch(function(){}); }
    if (window.wdBake) { try { job = Promise.resolve(window.wdBake()); } catch (e) { job = Promise.reject(e); } }
    else job = need().then(function(){ return window.wdBake(); });
    var cap = new Promise(function(ok){ setTimeout(function(){ ok(null); }, SHOT); });
    if (w) return Promise.race([job.then(function(o){
      return top.then(function(a){ return joined(a, o, f, vw, cv); }).then(function(x){ return ringed(x, r, vw, vh); }, function(){ return ringed(o, null, vw, vh); });
    }), cap]).then(function(s){ return s || null; }, function(){ return null; });
    return Promise.race([job.then(function(o){ return ringed(o, r, vw, vh); }), cap]).then(function(s){ return s || null; }, function(){ return null; });
  }
  function cropStyle(s, r, vw, vh){
    if (!r) return 'width:100%;left:0;top:0';
    var a = 1.5, min = 240, w = Math.min(vw, Math.max(min, Math.min(min * 1.25, Math.max(r.width + 48, (r.height + 32) * a)))), hh = w / a,
      x = Math.max(0, Math.min(vw - w, r.width + 48 > w ? r.left - 24 : r.left + r.width / 2 - w / 2)),
      y = Math.max(0, Math.min(vh - hh, r.height + 32 > hh ? r.top - 16 : r.top + r.height / 2 - hh / 2));
    return 'width:' + vw / w * 100 + '%;left:' + -x / w * 100 + '%;top:' + -y / hh * 100 + '%';
  }
  function picRow(){
    var m = box.m, s = m.shot, row = box.el.querySelector('.km-p');
    row.textContent = '';
    if (m.baking) { row.appendChild(h('span', {cls: 'km-th big no'}, ic('progress_activity'))); row.appendChild(h('span', {cls: 'km-m', text: '화면을 찍는 중'})); return; }
    if (!s) {
      row.appendChild(h('span', {cls: 'km-th big no'}, ic('report_problem')));
      row.appendChild(h('span', {cls: 'km-m'}, h('b', {text: '화면을 찍지 못했다'}), '자리와 메모만 간다'));
      row.appendChild(btn('rebake', '다시 찍기', 'txt'));
      return;
    }
    if (m.nopic) {
      row.appendChild(h('span', {cls: 'km-th big no'}, ic('image')));
      row.appendChild(h('span', {cls: 'km-m'}, h('b', {text: '메모와 자리만 간다'}), '그림과 누른 곳의 글은 뺐다'));
      row.appendChild(btn('addpic', '그림 넣기', 'txt'));
      return;
    }
    var im = h('img', {src: s.url, alt: ''}); im.setAttribute('style', cropStyle(s, m.r, m.data.vw, m.data.vh));
    row.appendChild(h('button', {type: 'button', cls: 'km-th big crop', 'data-a': 'view', title: '크게 보기', 'aria-label': '그림 크게 보기'}, im, h('span', {cls: 'km-zoom', text: '크게'})));
    row.appendChild(h('span', {cls: 'km-m'}, h('b', {text: '지금 화면을 팀원 모두가 본다'}), '보낸 뒤에는 지울 수 없다' + (s.masked ? ' · 입력칸 ' + s.masked + '곳은 가렸다' : '')));
    row.appendChild(ib('nopic', 'delete_outline', '그림 빼기'));
  }
  function bake(m){
    m.baking = true; m.shot = null;
    var job = shoot(m.r, m.data.vw, m.data.vh, m.far);
    m.job = job;
    job.then(function(s){ if (m.job !== job) return; m.baking = false; m.shot = s; if (box && box.m === m) picRow(); });
  }
  function fit(){
    if (!box) return;
    var e = box.el, r = box.m.near, vh = window.visualViewport ? visualViewport.height : innerHeight, hh = e.offsetHeight, t;
    if (!r) t = (vh - hh) / 2; else if (r.bottom + 8 + hh + 8 <= vh) t = r.bottom + 8; else if (r.top - 8 - hh >= 8) t = r.top - 8 - hh; else t = vh - hh - 8;
    e.style.top = Math.max(8, Math.min(t, vh - hh - 8)) + 'px';
    e.style.left = Math.max(8, Math.min(r ? r.left : (innerWidth - e.offsetWidth) / 2, innerWidth - e.offsetWidth - 8)) + 'px';
  }
  function err(t){
    if (!box) return;
    var p = box.el.querySelector('.km-err'), a = box.ta;
    p.hidden = !t; p.querySelector('span:last-child').textContent = t || '';
    a.classList.toggle('bad', !!t);
    if (t) a.setAttribute('aria-invalid', 'true'); else a.removeAttribute('aria-invalid');
  }
  function openBox(el, key0){
    if (box || !B) return;
    if (B.full) { say('한 번에 ' + MAX + '곳까지다. 담은 것을 먼저 보낸다'); return; }
    var scope = C.panelOf(el), sp = C.spotOf(el, scope), r = sp.r;
    var m = {key: key(Date.now(), Math.random()), r: r, near: sp.near, far: sp.far, nopic: '', shot: null, baking: true,
      data: {path: sp.path, title: sp.title, vw: sp.vw, vh: sp.vh, memo: '', selector: sp.selector, excerpt: el ? sp.said || excerpt(el) : '',
        rect: r ? {x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height)} : null}};
    bake(m);                                    /* 상자보다 먼저 — 누른 순간의 화면이다 */
    if (sp.far) { unplace(); C.far.place(r); C.far.fold(true); } else { C.far.unplace(); if (r) place(r); }
    var bt = boxText(B.n), sess = C.liveIssue(), live = scope && scope.getAttribute('data-panel') !== sess ? '' : sess;
    var ta = h('textarea', {rows: '3', 'aria-label': '메모', 'aria-describedby': 'km-err', placeholder: '무엇이 불편한가 — 첫 줄이 제목이 된다'});
    var e = h('div', {cls: 'markui km-box km-in', role: 'dialog', 'aria-label': '마크 메모'},
      h('div', {cls: 'km-bh'}, h('span', {cls: 'km-s km-el', text: el ? (sp.zone ? sp.zone + ' · ' : '') + (m.data.excerpt || m.data.selector) : '화면 전체'}), ib('cancel', 'close', '취소 (Esc)')),
      ta, h('p', {cls: 'km-err', id: 'km-err', role: 'alert', hidden: true}, ic('report_problem'), h('span')),
      h('div', {cls: 'km-p'}),
      h('div', {cls: 'km-bb'}, btn('more', bt.more, '', {title: 'Ctrl+Shift+Enter', disabled: bt.full}), btn('done', bt.done, 'pri', {title: 'Ctrl+Enter'}),
        live ? btn('sess', '#' + live + ' 세션에 보내기', 'sess', {title: '이 이슈의 산 세션에 메모와 그림을 보낸다 — 담당자에게는 안 간다', 'data-iid': live}) : null));
    var back = D.activeElement && D.activeElement !== D.body ? D.activeElement : null;
    /* 돌아갈 자리는 찍은 요소(마우스로 누른 글 조각이면 그것을 품은 링크·단추), 화면 전체면 그 전 초점 — 띠의 단추는 아니다 */
    var spot = el && (el.closest('a[href],button,input,select,textarea,summary,[tabindex]') || el);
    if (sp.far && !key0) spot = null;          /* 셸의 탭·메뉴를 마우스로 찍었으면 초점은 칸의 띠로 — 셸에 두면 칸의 키가 안 먹는다 */
    box = {el: e, m: m, ta: ta, back: spot || (back && !ours(back) ? back : null)};
    D.body.appendChild(e);
    ta.addEventListener('input', function(){ err(''); });
    picRow(); paint(); fit(); if (sp.far) window.focus(); ta.focus();
    /* 상자가 열린 동안은 저절로 안 보낸다(판단 12) — 서버에 20초마다 알린다. 끊기면 마지막 알림에서 조용한 시간이 지난 뒤 간다 */
    op('hold'); clearInterval(T.hold); T.hold = setInterval(function(){ if (box) op('hold'); }, HOLD);
  }
  function closeBox(release){
    clearInterval(T.hold);
    if (!box) return;
    box.el.remove(); var back = box.back; box = null; unplace(); C.far.unplace(); C.far.fold(false);
    if (release) op('release');
    paint();
    return back;
  }
  /* 상자를 닫으면 찍던 자리로 초점이 돌아온다 — 키보드로 이어 찍는다 */
  function regain(back){
    if (back && back.isConnected && back.focus && back !== D.body) { back.focus(); if (back.ownerDocument.activeElement === back) return; }
    var w = band && band.querySelector('[data-a=whole]'); if (w) w.focus();
  }
  function cancel(){ regain(closeBox(true)); }
  function busy(v){ if (box) [].forEach.call(box.el.querySelectorAll('.km-bb .km-b'), function(b){ b.disabled = v || (b.getAttribute('data-a') === 'more' && boxText(B.n).full); }); }
  /* 담기 — 그림을 찍는 중이어도 누를 수 있다. 굽기 상한까지 기다렸다가 없이 간다. 못 담으면 상자가 글을 든 채 남는다 */
  function take(how){
    if (!pressOk(box, Date.now(), againMs())) return;
    var memo = box.ta.value.trim(), m = box.m;
    if (!memo) { err('메모가 비어 있다. 한 줄 적는다'); box.ta.focus(); return; }
    box.go = Date.now(); m.data.memo = memo;
    if (how === 'sess') { toSession(m); return; }
    box.busy = true; busy(true);
    m.job.then(function(s){
      var f = new FormData(), np = m.nopic || (s ? '' : 'fail');
      f.append('token', C.token); f.append('key', m.key); f.append('payload', JSON.stringify(m.data)); f.append('nopic', np);
      f.append('masked', s && !np ? String(s.masked) : '0');
      if (!np) f.append('pic', s.blob, 'mark.jpg');
      return fetch(WDB + '/mark/add', {method: 'POST', credentials: 'same-origin', headers: {Accept: 'application/json'}, body: f}).then(json);
    }).then(function(x){
      if (!box || box.m !== m) return;
      if (!x.ok) { box.busy = false; busy(false); err(x.j.error || '담지 못했다'); if (x.j.batch && x.j.batch.state) apply(x.j.batch); return; }
      var back = closeBox(false); apply(x.j); buzz();
      if (how === 'done') off(); else regain(back);
    }, function(){ if (box && box.m === m) { box.busy = false; busy(false); err('담지 못했다 — 연결을 확인해라'); } });
  }
  /* 「#N 세션에 보내기」 — 지금 갈래와 같은 길이다. 담당자에게는 안 가고 마킹은 켜진 채다 */
  function toSession(m){
    var b = box.el.querySelector('[data-a=sess]'), iid = b && b.getAttribute('data-iid'), label = b && b.textContent;
    if (!iid) return;
    box.busy = true; busy(true); b.textContent = '찍어서 보내는 중…';
    var body = 'token=' + encodeURIComponent(C.token) + '&payload=' + encodeURIComponent(JSON.stringify(m.data));
    fetch(WDB + '/issues/' + iid + '/sessionchat/mark', {method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/x-www-form-urlencoded', Accept: 'application/json'}, body: body})
      .then(json).then(function(x){
        if (!box || box.m !== m) return;
        if (!x.ok) { box.busy = false; busy(false); b.textContent = label; err(x.j.error || '세션에 보내지 못했다'); return; }
        regain(closeBox(true)); say(x.j.note || '세션에 보냈다');
      }, function(){ if (box && box.m === m) { box.busy = false; busy(false); b.textContent = label; err('세션에 보내지 못했다 — 연결을 확인해라'); } });
  }
  function showView(){
    var s = box && box.m.shot; if (!s) return;
    view = h('div', {cls: 'markui km-view', role: 'dialog', 'aria-label': '찍은 화면'},
      h('header', null, h('span', {cls: 'km-el', text: box.m.data.title}), ib('unview', 'close', '닫기 (Esc)')),
      h('div', {tabindex: '0'}, h('img', {src: s.url, alt: '찍은 화면'})));
    D.body.appendChild(view); view.querySelector('button').focus();
  }
  function hideView(){ if (view) { view.remove(); view = null; var b = box && box.el.querySelector('[data-a=view]'); if (b) b.focus(); } }

  var ACT = {
    on: start, off: off, whole: function(){ openBox(null); }, tosend: toSend, away: away,
    list: function(){ open = !open; paint(); var b = band && band.querySelector('[data-a=list]'); if (b) b.focus(); },
    shut: function(){ open = false; paint(); },
    drop: function(b){ op('drop', b.getAttribute('data-k')); }, undrop: function(b){ op('undrop', b.getAttribute('data-k')); }, dropall: function(){ op('dropall'); },
    undo: undo, hush: function(b){ op('hush', b.getAttribute('data-k')); },
    cancel: cancel, more: function(){ take('more'); }, done: function(){ take('done'); }, sess: function(){ take('sess'); },
    nopic: function(){ box.m.nopic = 'user'; picRow(); }, addpic: function(){ box.m.nopic = ''; picRow(); },
    rebake: function(){ bake(box.m); picRow(); }, view: showView, unview: hideView
  };

  /* ── 손 ── */
  function esc(){ if (box) cancel(); else if (open) ACT.list(); else off(); }
  function ours(t){ return C.ours(t) || !!(t && t.closest && t.closest('.markui')); }
  function stopE(e){ e.preventDefault(); e.stopPropagation(); }
  function wire(){
    D.addEventListener('click', function(e){
      if (!C) return;
      var t = e.target, a = t.closest && t.closest('.km-band [data-a], .km-box [data-a], .km-note [data-a], .km-note.pill, .km-view [data-a]');
      if (a) { stopE(e); if (!a.disabled) ACT[a.getAttribute('data-a')](a); return; }
      /* 머리 단추 — 상자가 열려 있으면 Esc 처럼 상자만, 유예 중이면 되돌리기, 마킹 중이면 끄기(보내기). 화면 보내기의 `p` 가 누른 것(사람이 누르지 않은 click)은
         「화면 보내기」로 바꾸기다 — 꺼지고, 담은 것은 남는다(판단표 8절) */
      var ts = t.closest && t.closest('.topsend');
      if (ts && (box || on || (B && B.state === 'grace'))) {
        stopE(e);
        if (!e.isTrusted && !box) toSend(); else toggle();
        return;
      }
      if (!on || ours(t)) return;
      stopE(e);
      if (box) return;
      /* 키보드로 누른 click 은 좌표가 0,0 이다 — 초점이 있는 요소를 찍는다 */
      var key0 = e.detail === 0 && !e.clientX && !e.clientY, ae = D.activeElement;
      var el = key0 ? (ae && ae !== D.body && !ours(ae) ? ae : t) : D.elementFromPoint(e.clientX, e.clientY) || t;
      if (ours(el)) return;
      openBox(el === D.body || el === R ? null : el);
    }, true);
    function block(e){ if (on && !ours(e.target)) stopE(e); }
    D.addEventListener('pointerdown', block, true);
    D.addEventListener('mousedown', block, true);
    D.addEventListener('contextmenu', function(e){ if (on && !ours(e.target)) e.preventDefault(); }, true);    /* 길게 누르기 메뉴도 막는다 */
    D.addEventListener('mousemove', function(e){
      if (!on || box || matchMedia('(pointer:coarse)').matches) return;
      C.far.unplace();
      var el = D.elementFromPoint(e.clientX, e.clientY);
      if (!el || ours(el) || el === D.body || el === R) { unplace(); return; }
      place(el.getBoundingClientRect());
    }, true);
    D.addEventListener('focusin', function(e){
      if (!on || box || !e.target.getBoundingClientRect) return;
      if (ours(e.target)) { unplace(); return; }
      place(e.target.getBoundingClientRect());
    });
    /* Ctrl+Enter 보내기, Ctrl+Shift+Enter 담고 더 찍기, Esc 는 상자 → 목록 → 마킹. 한글 조합 중에는 안 받는다 */
    window.addEventListener('keydown', function(e){
      if (!C || e.isComposing || e.keyCode === 229) return;
      if (view) { if (e.key === 'Escape' && !e.defaultPrevented) { stopE(e); hideView(); } return; }
      if (box && e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { stopE(e); take(e.shiftKey ? 'more' : 'done'); return; }
      if (e.key !== 'Escape' || e.defaultPrevented) return;
      if (box || open || on) { stopE(e); esc(); }
    }, true);
    D.addEventListener('visibilitychange', function(){ if (vis()) read(); else { clearTimeout(T.poll); clearTimeout(T.fade); } });
    window.addEventListener('focus', paint);
    window.addEventListener('resize', fit);
    if (window.visualViewport) visualViewport.addEventListener('resize', fit);
  }

  window.wdMarkKeeper = {
    /* ctx — mark.js 가 넘긴다: tog·token·face·ours·panelOf·spotOf·far·liveIssue·float·nochrome·send·batch */
    start: function(ctx){
      var first0 = !C;
      C = ctx;
      if (first0) wire();
      if (ctx.batch && ctx.batch.state) apply(ctx.batch); else read();
      return {toggle: toggle, on: function(){ return on; }, set: function(v){ if (v) { if (!on) start(); } else if (on || box) away(); }};
    },
    status: function(){ return B; }
  };
})();
