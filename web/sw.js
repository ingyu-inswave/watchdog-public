/* 관제소 서비스 워커(이슈 #2406 W1) — 표준 웹 푸시(VAPID)를 받아 알림을 띄우고, 탭하면 관제소 화면을 연다.
   콘솔이 `{접두}/sw.js` 고정 주소로 낸다(`console.py` — 해시 이름이 아니다: 서비스 워커 주소는 바뀌면 안 된다). 범위는
   `{접두}/` 이고 등록은 웹 푸시 플러그인 화면 스크립트가 한다. 본문에 비밀이 없다 — 토큰 없이 열린다.

   push 평문은 팀 웹 푸시 서버(EdgeSquare)가 싣는 `{v, eventId, title, body, tag?, url?, actions?, closeTags?}` 다. 못 읽거나
   객체가 아니면 빈 객체로 보고 **알림은 늘 띄운다**(userVisibleOnly 구독 — 안 띄우면 브라우저가 구독을 거둔다). 맨 위 카드
   (`wd.status`)도 같다 — 관제소 창이 앞에 있어도 같은 표지로 소리 없이 바꿔 낀다. 안 띄우면 서버는 보낸 줄 알고 한 시간까지(밤이면
   아침까지) 다시 안 써서 「늘 서 있는 카드」가 사라진다(이슈 #20072 판단 11).
   관측(수신·탭·단추·거둔 수)은 `{접두}/webpush/event` 에 GET 한 줄로 알린다 — 서비스 워커에는 콘솔 토큰이 없어 토큰 검사
   POST 를 못 쓴다. 플러그인이 꺼져 404 여도 알림 동작은 같다. 폰이 관제소에 못 닿으면 기록을 캐시 `wp-events` 에 두었다가 다음
   알림·탭·앱 열기 때 폰이 겪은 시각(`t`)과 함께 보낸다 — 버리면 「안 온 알림」과 「기록만 빠진 알림」이 안 갈린다. */
'use strict';

var B = (function(){
  try { return new URL(self.registration.scope).pathname.replace(/\/$/, ''); } catch (e) { return ''; }
})();

/* 아이콘 — 등록 주소의 쿼리 `icon`(관제소 192px 앱 아이콘 자산 경로). 해시 자산 주소를 이 파일에 박지 않는다. 같은 출처
   자산 경로(`{접두}/assets/`)만 받는다. 없으면 아이콘 없이 띄운다. */
var ICON = (function(){
  try {
    var v = new URL(self.location.href).searchParams.get('icon') || '';
    return v.indexOf(B + '/assets/') === 0 ? v : '';
  } catch (e) { return ''; }
})();

/* 알림 하나의 소리·작은 아이콘(badge)·큰 아이콘(icon)을 표지(tag)와 카드 주소 쿼리로 고른다(이슈 #20072) — 순수 함수.
   표지: `n<id>` 권한 요청 등 할 일(소리), `wd.dec.<이슈>` 그 이슈의 결정 장(소리, 이슈 #20415), `wd.talk.<이슈>` 내 글에 온 답(소리),
   `i<id>` 확인할 것·소식 낱장, `wd.status` 맨 위 카드(할 일 요약 — 소리 없음. 상태는 주소 쿼리 `wdc=new|calm|unknown`, 안 본 할 일 수는
   `wdn`), `wd.acct` 한도 카드. 그 밖은 소리와 앱 아이콘이다.
   갈래는 제목 머리 말이다(이슈 #20415 판 3) — 제목이 `답 필요 · `·`이상 · `·`결과 · `·`기록 · ` 로 시작하면 `n<id>`·`i<id>`·`wd.dec.<이슈>` 의 큰 아이콘이
   그 갈래 그림(`LANE_ICON`)이 된다. 머리 말 없는 옛 알림은 그대로다. `wd.talk`·`wd.status`·`wd.acct` 는 제목과 상관없이 위 규칙 그대로.
   소리 약속은 주소 쿼리 `wds` 가 싣는다 — `wds=0` 은 「조용히 바꿔 낀다」(결정 장이 15분 안에 다시 올 때·낱장 `i<id>`)로 `wd.status`·`wd.acct`
   를 뺀 모든 표지에서 그림은 그대로 두고 소리만 끈다. `wd.acct` 는 `wds=1` 일 때만 울린다(이슈 #20290). 맨 위 카드는 울리지 않는다.
   작은 아이콘은 늘 관제소 레이더다 — 상태 표시줄에는 앱 이름이 없어 그림 혼자 어디서 온 알림인지 말해야 하고, 안 주면 브라우저 그림이
   선다(이슈 #20139). 안 본 할 일(`n<id>`·`wd.dec.<이슈>`, 카드는 `wdc=new`)에만 점이 붙은 레이더(`-todo`)를 쓴다. 그림을 바꾸면 파일 이름도 바꾼다(하루 캐시).
   자산은 고정 이름이라 위 「해시 자산 주소를 박지 않는다」에 안 걸린다 — 이름만 적고 접두는 `B` 로 붙인다. */
function asset(name){ return B + '/assets/' + name; }
/* 제목 머리 말 → 갈래 큰 아이콘 — `notify.LANE_HEAD` 값과 같다(파이썬 시험이 이 표를 읽어 대조한다) */
var LANE_ICON = {'답 필요': 'notif-lane-ask-192.png', '이상': 'notif-lane-alert-192.png',
                 '결과': 'notif-lane-result-192.png', '기록': 'notif-lane-log-192.png'};
function laneIcon(title){
  title = String(title || '');
  for (var head in LANE_ICON) if (title.indexOf(head + ' · ') === 0) return asset(LANE_ICON[head]);
  return '';
}
/* 갈래 알림 본문의 둘째 줄 되살리기 — 보내는 쪽이 제어 글자를 펴서 `요지\n→ 갈 곳` 이 `요지 → 갈 곳` 으로 온다.
   제목에 머리 말이 있을 때만, 마지막 ` → ` 하나만 줄바꿈으로 되돌린다(요지 안의 화살표는 그대로). 머리 말 없는 알림은 건드리지 않는다 */
function unflat(title, body){
  body = String(body || '');
  if (!laneIcon(title)) return body;
  var i = body.lastIndexOf(' \u2192 ');
  return i < 0 ? body : body.slice(0, i) + '\n\u2192 ' + body.slice(i + 3);
}
function look(tag, url, title){
  tag = String(tag || '');
  var lane = laneIcon(title);
  var q = null;
  try { q = new URL(String(url || ''), self.location.origin).searchParams; } catch (e) { q = null; }
  var quiet = !!q && q.get('wds') === '0' && tag !== STATUS && tag !== ACCT;      /* 조용히 바꿔 낀 장 — 그림은 그대로, 소리만 끈다 */
  if (/^n\d+$/.test(tag)) return {silent: quiet, badge: asset('badge-radar-todo-96.png'), icon: lane || asset('notif-todo-192.png')};
  if (/^wd\.dec\.\d+$/.test(tag)) return {silent: quiet, badge: asset('badge-radar-todo-96.png'), icon: lane || asset('notif-todo-192.png')};
  if (/^wd\.talk\.\d+$/.test(tag)) return {silent: quiet, badge: asset('badge-radar-96.png'), icon: asset('notif-reply-192.png')};
  if (/^i\d+$/.test(tag)) return {silent: quiet, badge: asset('badge-radar-96.png'), icon: lane || ICON};
  if (tag === STATUS) {
    var st = q ? q.get('wdc') : '', n = q ? parseInt(q.get('wdn') || '', 10) : NaN;
    if (st === 'new') return {silent: !(q && q.get('wds') === '1'), badge: asset('badge-radar-todo-96.png'),
      icon: n >= 1 ? asset('notif-count-' + (n > 9 ? '9plus' : n) + '-192.png') : ICON};
    if (st === 'calm') return {silent: true, badge: asset('badge-radar-96.png'), icon: asset('notif-calm-192.png')};
    if (st === 'unknown') return {silent: true, badge: asset('badge-radar-96.png'), icon: asset('notif-unknown-192.png')};
    return {silent: true, badge: asset('badge-radar-96.png'), icon: ICON};
  }
  if (tag === ACCT) {
    /* 한도 알림 카드(이슈 #20290) — 소리 차례(`acct_limit` + 소리 표지)·자동 전환 실패만 주소 쿼리 `wds=1`, 표지 없는 고쳐 쓰기는 조용히(`plugins/webpush/wpsend.py`) */
    return {silent: !(q && q.get('wds') === '1'), badge: asset('badge-radar-96.png'), icon: ICON};
  }
  return {silent: quiet, badge: asset('badge-radar-96.png'), icon: ICON};
}

/* 갈 곳 없는 알림이 여는 주소 — 고른 첫 화면(이슈 #20025). 워커가 연 이동은 앱 안 링크와 머리가 같아 서버가 못 가르므로 표지를 단다 */
function home(){ return self.registration.scope + '?open=1'; }

var EV_BOX = 'wp-events', EV_MAX = 50;

/* 기록 한 줄을 보낸다 — 서버가 받았거나 거절(4xx)했으면 true, 못 닿았거나 5xx 면 false(다음에 다시) */
async function sendEvent(url){
  try { return (await fetch(url, {cache: 'no-store', credentials: 'same-origin'})).status < 500; } catch (e) { return false; }
}

/* 밀린 기록을 오래된 것부터 보낸다. 하나가 못 닿으면 멈춘다(나머지도 못 닿는다) */
async function flushEvents(){
  try {
    var box = await caches.open(EV_BOX), keys = await box.keys();
    for (var i = 0; i < keys.length; i++) {
      if (!await sendEvent(keys[i].url)) return;
      await box.delete(keys[i]);
    }
  } catch (e) { /* 기록은 부가 기능 — 알림을 막지 않는다 */ }
}

/* 먼저 적고 보낸다 — 보내는 중에 워커가 꺼져도 기록이 남는다. 캐시를 못 쓰면 한 번 보내고 만다 */
async function seen(entry){
  var q = new URLSearchParams();
  Object.keys(entry).forEach(function(k){ q.set(k, String(entry[k])); });
  q.set('t', String(Date.now()));
  var url = new URL(B + '/webpush/event?' + q.toString(), self.location.origin).href;
  try {
    var box = await caches.open(EV_BOX);
    await box.put(url, new Response(''));
    var keys = await box.keys();
    for (var i = 0; i < keys.length - EV_MAX; i++) await box.delete(keys[i]);
  } catch (e) { await sendEvent(url); return; }
  await flushEvents();
}

self.addEventListener('install', function(){ self.skipWaiting(); });
self.addEventListener('activate', function(event){ event.waitUntil(self.clients.claim()); });
/* 화면이 열리면 밀린 기록을 보내라고 부른다(`plugins/webpush/web/webpush.js`) */
self.addEventListener('message', function(event){
  if (event.data && event.data.type === 'wp-flush') event.waitUntil(flushEvents());
  if (event.data && event.data.type === 'wd-seen' && event.source) event.waitUntil(sawWin(event.source.id));
});

/* 맨 위 카드의 고정 표지 — `plugins/webpush/wpsend.py` 의 STATUS_TAG 와 같은 값 */
var STATUS = 'wd.status';
/* 한도 알림 카드의 고정 표지 — `notify.ACCT_TAG` 와 같은 값. 한 판에 카드 하나를 고쳐 쓴다 */
var ACCT = 'wd.acct';

/* 발송 번호(시각 순 정수 글)가 b 보다 뒤인가 — 19자리라 숫자로 못 바꾼다 */
function later(a, b){ return a.length !== b.length ? a.length > b.length : a > b; }

async function onPush(event){
  var data;
  try { data = event.data ? event.data.json() : {}; } catch (e) { data = {}; }
  if (data === null || typeof data !== 'object' || Array.isArray(data)) data = {};

  /* 거두기 — 이미 떠 있는 같은 tag 알림을 먼저 닫는다. 닫기가 실패해도 새 알림은 띄운다 */
  var closed = 0;
  try {
    var tags = Array.isArray(data.closeTags) ? data.closeTags : [];
    for (var i = 0; i < tags.length; i++) {
      var open = await self.registration.getNotifications({tag: String(tags[i])});
      open.forEach(function(n){ n.close(); });
      closed += open.length;
    }
  } catch (e) { /* 아래 showNotification 이 이 push 의 할 일이다 */ }

  var actions = Array.isArray(data.actions) ? data.actions.filter(function(a){ return a && typeof a === 'object' && a.action; }) : [];
  var actionUrls = {};
  actions.forEach(function(a){ if (a.url) actionUrls[a.action] = String(a.url); });
  var opts = {
    body: typeof data.body === 'string' ? data.body : '',
    data: {url: typeof data.url === 'string' ? data.url : '', actionUrls: actionUrls, eventId: String(data.eventId || '')},
    actions: actions.map(function(a){ return {action: String(a.action), title: String(a.title || a.action)}; })
  };
  if (data.tag) opts.tag = String(data.tag);
  var title = typeof data.title === 'string' && data.title ? data.title : '관제소';
  opts.body = unflat(title, opts.body);      /* 갈래 알림이면 `요지 → 곳` 을 두 줄로 */
  var lk = look(opts.tag, opts.data.url, title);
  if (lk.icon) opts.icon = lk.icon;
  if (lk.badge) opts.badge = lk.badge;
  if (lk.silent) opts.silent = true;
  /* 같은 표지로 바꿔 낀 할 일·결정 장·답·한도 카드도 소리가 나야 한다 (조용한 장은 위 `silent` 가 막는다) — tag 가 있을 때만 쓸 수 있다 */
  else if (opts.tag && (/^n\d+$/.test(opts.tag) || /^wd\.dec\.\d+$/.test(opts.tag) || /^wd\.talk\.\d+$/.test(opts.tag) || opts.tag === STATUS || opts.tag === ACCT)) opts.renotify = true;
  if (opts.tag === STATUS) {
    try {
      var cards = await self.registration.getNotifications({tag: STATUS});
      if (cards.length && later(String((cards[0].data || {}).eventId || ''), opts.data.eventId)) {
        title = cards[0].title; opts.body = cards[0].body; opts.data = cards[0].data;      /* 늦게 온 옛 카드 — 떠 있는 새 건수를 지킨다 */
        if (cards[0].icon) opts.icon = cards[0].icon;
        if (cards[0].badge) opts.badge = cards[0].badge;
      }
    } catch (e) { /* 못 재면 받은 대로 띄운다 */ }
  }
  await self.registration.showNotification(title, opts);
  await seen({type: 'push', eventId: String(data.eventId || ''), tag: String(data.tag || ''), closed: closed,
              maxActions: self.Notification && Notification.maxActions !== undefined ? Notification.maxActions : -1});
}
self.addEventListener('push', function(event){ event.waitUntil(onPush(event)); });

/* 창에 「이 주소를 위에 덮어 띄워라」를 건넨다(`web/noteover.js`). 답을 기다리는 `wait(ms)` 를 준다 — 덮었으면 true, 못 덮거나 답이 없으면 false */
var OVER_MS = 1500, KNOWN_MS = 8000;      /* `wd-seen` 을 보낸 창은 답할 스크립트가 있다 — 얼어 있던 폰 화면이 깨어날 때까지 더 기다린다 */
function over(win, url){
  var ch = new MessageChannel(), answer = new Promise(function(done){
    ch.port1.onmessage = function(e){ ch.port1.close(); done(e.data === true); };
  });
  win.postMessage({type: 'wd-over', url: url}, [ch.port2]);
  return function(ms){
    return Promise.race([answer, new Promise(function(done){ setTimeout(function(){ ch.port1.close(); done(false); }, ms); })]);
  };
}

/* 마지막으로 보던 창 — 화면이 앞에 올 때마다 `web/noteover.js` 가 알리고 창 id 만 적는다(워커는 수시로 꺼져 캐시에 둔다). `matchAll` 의
   차례는 본 차례가 아니다(Chrome 155 실측) */
var SEEN_BOX = 'wd-seen', SEEN_KEY = B + '/wd-seen';
async function sawWin(id){
  try { await (await caches.open(SEEN_BOX)).put(SEEN_KEY, new Response(String(id))); } catch (e) { /* 못 적으면 첫 창 */ }
}
async function seenId(){
  try { var r = await (await caches.open(SEEN_BOX)).match(SEEN_KEY); return r ? await r.text() : ''; } catch (e) { return ''; }
}
function lastWin(wins, id){
  function one(f){ return wins.filter(f)[0]; }
  return one(function(w){ return w.focused && w.id === id; }) || one(function(w){ return w.focused; }) || one(function(w){ return w.id === id; })
    || one(function(w){ return w.visibilityState === 'visible'; }) || wins[0] || null;
}

/* 관제소 안 주소인가 — 같은 출처이고 접두 안이다 */
function inside(u){ return u.origin === self.location.origin && (u.pathname + '/').indexOf(B + '/') === 0; }

/* 연다(이슈 #20043) — 마지막으로 보던 관제소 창(`lastWin`, iframe 은 뺀다)을 앞으로 가져와 그 위에 덮는다. 보던 화면은 안 바뀐다.
   덮지 못하는 화면이면 그 창을 옮기고 `wd-moved` 로 알린다(`web/noteback.js` 가 「보던 화면으로」를 낸다). 창이 없거나 막히거나 다른
   출처 주소면 새 창이다. 건네기가 앞으로 가져오기보다 먼저다 — 앞에 온 화면이 스스로 다시 받기(`web/fresh.js`) 전에 판이 선다.
   따로 창(`chrome=0`, 이슈 #20297)은 고르지 않는다 — 후보가 따로 창뿐이면 새 창이다. */
async function openUrl(url){
  var target = new URL(url || home(), self.location.origin), win = null, id = '';
  if (inside(target)) {
    var wins = await self.clients.matchAll({type: 'window', includeUncontrolled: true});
    id = await seenId();
    win = lastWin(wins.filter(function(w){ var u = new URL(w.url); return w.frameType !== 'nested' && inside(u) && u.searchParams.get('chrome') !== '0'; }), id);
  }
  if (win) {
    var wait = target.href === home() ? null : over(win, target.href), ms = win.id === id ? KNOWN_MS : OVER_MS;
    try {
      await win.focus();
      if (wait && await wait(ms)) return;      /* 시한은 앞으로 온 뒤부터 잰다 */
      var moved = await win.navigate(target.href);
      if (moved) moved.postMessage({type: 'wd-moved'});
      return;
    } catch (e) { if (wait && await wait(0)) return; }      /* 막히면 새 창으로 — 이미 덮었으면 둘을 열지 않는다 */
  }
  /* 폰 앱은 새 창 대신 쓰던 창을 옮길 수 있다 — 앞 자리가 없으면 도착한 쪽이 단추를 안 낸다 */
  var made = await self.clients.openWindow(target.href);
  if (made) made.postMessage({type: 'wd-moved'});
}

/* 못 열었으면 알림을 소리 없이 되돌린다 — 누름 한 번의 허가를 `focus` 가 쓰면 새 창도 막혀(Chrome) 누른 알림만 사라진다 */
async function tapped(n, url){
  try { await openUrl(url); }
  catch (e) {
    await self.registration.showNotification(n.title || '관제소', {body: n.body || '', data: n.data, tag: n.tag || '', icon: n.icon || '',
      badge: look(n.tag, (n.data || {}).url).badge,
      actions: n.actions || [], silent: true});
  }
}

/* 밀어 치움(이슈 #20072 판단 9) — 누르지 않고 치운 알림도 기록한다. 서버가 그 할 일을 「봤다」로 센다 */
self.addEventListener('notificationclose', function(event){
  var n = event.notification, d = n.data || {};
  event.waitUntil(seen({type: 'close', eventId: String(d.eventId || ''), tag: n.tag || ''}));
});

self.addEventListener('notificationclick', function(event){
  event.notification.close();
  var d = event.notification.data || {};
  var url = event.action ? (d.actionUrls || {})[event.action] : d.url;
  var logged = seen({type: 'click', eventId: String(d.eventId || ''), tag: event.notification.tag || '',
                     action: event.action || 'body'});
  event.waitUntil(Promise.all([logged, tapped(event.notification, url || home())]));
});
