/* 관제소 서비스 워커(이슈 #2406 W1) — 표준 웹 푸시(VAPID)를 받아 알림을 띄우고, 탭하면 관제소 화면을 연다.
   콘솔이 `{접두}/sw.js` 고정 주소로 낸다(`console.py` — 해시 이름이 아니다: 서비스 워커 주소는 바뀌면 안 된다). 범위는
   `{접두}/` 이고 등록은 웹 푸시 플러그인 화면 스크립트가 한다. 본문에 비밀이 없다 — 토큰 없이 열린다.

   push 평문은 팀 웹 푸시 서버(EdgeSquare)가 싣는 `{v, eventId, title, body, tag?, url?, actions?, closeTags?}` 다. 못 읽거나
   객체가 아니면 빈 객체로 보고 **알림은 늘 띄운다**(userVisibleOnly 구독 — 안 띄우면 브라우저가 구독을 거둔다).
   관측(수신·탭·단추·거둔 수)은 `{접두}/webpush/event` 에 GET 한 줄로 알린다 — 서비스 워커에는 콘솔 토큰이 없어 토큰 검사
   POST 를 못 쓴다. 플러그인이 꺼져 404 여도 알림 동작은 같다. */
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

function home(){ return self.registration.scope; }

function seen(entry){
  var q = new URLSearchParams();
  Object.keys(entry).forEach(function(k){ q.set(k, String(entry[k])); });
  return fetch(B + '/webpush/event?' + q.toString(), {cache: 'no-store', credentials: 'same-origin'})
    .catch(function(){});
}

self.addEventListener('install', function(){ self.skipWaiting(); });
self.addEventListener('activate', function(event){ event.waitUntil(self.clients.claim()); });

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
  if (ICON) opts.icon = ICON;
  await self.registration.showNotification(typeof data.title === 'string' && data.title ? data.title : '관제소', opts);
  await seen({type: 'push', eventId: String(data.eventId || ''), tag: String(data.tag || ''), closed: closed,
              maxActions: self.Notification && Notification.maxActions !== undefined ? Notification.maxActions : -1});
}
self.addEventListener('push', function(event){ event.waitUntil(onPush(event)); });

/* 연다 — 같은 출처의 열린 창이 있으면 그 창을 옮기고 앞으로, 없거나 막히면 새 창 */
async function openUrl(url){
  var target = new URL(url || home(), self.location.origin).href;
  var wins = await self.clients.matchAll({type: 'window', includeUncontrolled: true});
  for (var i = 0; i < wins.length; i++) {
    if (new URL(wins[i].url).origin !== self.location.origin) continue;
    try {
      var moved = await wins[i].navigate(target);
      await (moved || wins[i]).focus();
      return;
    } catch (e) { break; }      /* navigate 가 막히면 새 창으로 */
  }
  await self.clients.openWindow(target);
}

self.addEventListener('notificationclick', function(event){
  event.notification.close();
  var d = event.notification.data || {};
  var url = event.action ? (d.actionUrls || {})[event.action] : d.url;
  var logged = seen({type: 'click', eventId: String(d.eventId || ''), tag: event.notification.tag || '',
                     action: event.action || 'body'});
  event.waitUntil(Promise.all([logged, openUrl(url || home())]));
});
