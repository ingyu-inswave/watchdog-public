(function(){
  /* 알림이 보던 창을 옮겼을 때의 「보던 화면으로」 단추(이슈 #20043). 스크립트가 없는 화면(사진·리포트 원문)에는 알림 판
     (`web/noteover.js`)을 못 띄워 서비스 워커가 창을 옮기고 도착한 쪽에 `wd-moved` 를 보낸다. 셸 번들과 승인 화면(`permask.py`, CSP 해시)이 싣는다.
     돌아갈 자리는 브라우저 방문 기록(Navigation API)에서만 찾는다 — 주소를 넘기거나 적지 않는다. 앞 자리가 없거나(새 창) 다른 출처면
     단추를 안 낸다. `sessionStorage['wd.nb']` 는 {도착한 자리 열쇠: 보던 자리 열쇠}이고 열쇠는 브라우저가 준 난수다. */
  var N = window.navigation, K = 'wd.nb';
  if (!N || !N.activation || window.top !== window) return;
  function map(){ try { return JSON.parse(sessionStorage.getItem(K) || '{}') || {}; } catch (e) { return {}; } }
  function put(k, v){
    var m = map(); m[k] = v;
    try { sessionStorage.setItem(K, JSON.stringify(m)); } catch (e) { /* 못 두면 단추가 없다 */ }
  }
  function path(u){ try { return new URL(u).pathname.replace(/(\/perm\/[^\/]+)\/answer$/, '$1'); } catch (e) { return ''; } }
  function has(k){ return !!k && N.entries().some(function(x){ return x.key === k; }); }
  function show(){
    var c = N.currentEntry, k = c && map()[c.key];
    if (!has(k) || document.querySelector('.nback')) return;
    var b = document.createElement('button'), m = document.querySelector('main[data-perm]');
    b.type = 'button'; b.className = 'btn nback'; b.textContent = '← 보던 화면으로';
    b.addEventListener('click', function(){ N.traverseTo(k); });
    if (m) m.insertBefore(b, m.firstChild); else document.body.appendChild(b);
  }
  var A = N.activation, from = A.from, cur = A.entry;
  if (!cur) return;
  /* 답을 보낸 뒤 화면처럼 같은 쪽이 이어지면 보던 자리도 잇는다 */
  if (from && A.navigationType !== 'traverse' && map()[from.key] && path(from.url) === path(cur.url)) put(cur.key, map()[from.key]);
  show();
  if (!navigator.serviceWorker) return;
  navigator.serviceWorker.addEventListener('message', function(e){
    if (!e.data || e.data.type !== 'wd-moved') return;
    if (!from || A.navigationType !== 'push' || N.currentEntry.key !== cur.key) return;
    /* 승인 화면에서 다음 알림을 눌렀으면 그 앞에 보던 자리로 */
    var k = map()[from.key] || (/\/perm\//.test(path(from.url)) ? '' : from.key);
    if (k) { put(cur.key, k); show(); }
  });
  navigator.serviceWorker.startMessages();
})();
