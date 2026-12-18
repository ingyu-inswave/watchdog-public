(function(){
  /* 웹 푸시 구독(이슈 #2406 W2) — 웹 푸시 플러그인의 전 화면 스크립트. 화면 `/webpush` 의 카드(`#webpush-card`)가 있으면 상태 줄과
     「구독」·「해지」·「시험 알림」 단추를 맡고, 어느 화면에서든 이미 구독한 기기면 같은 구독을 서버에 가끔 다시 올린다(끝점이 바뀌었을 수 있다 —
     같은 기기 키는 서버가 갈아 끼운다). 앱을 열거나 뒤에 있던 앱이 앞으로 올 때 원장에서 이미 거둔 알림이 기기에 떠 있으면 닫는다(W4).
     서비스 워커는 콘솔의 고정 주소 `{접두}/sw.js`, 범위 `{접두}/` 다. 아이콘은 카드가 준 192px 앱 아이콘 자산 경로를 등록 쿼리로 넘긴다.
     기기 난수(8자)는 이 브라우저 `localStorage` 에 둔다 — 기기 키는 서버가 `<접두>-<난수>` 로 짓는다. 남이 쓰는 키(409
     `DEVICE_KEY_TAKEN`)면 난수를 새로 뽑아 한 번 더 시도한다. 브라우저는 팀 웹 푸시 서버에 닿지 않는다(모두 관제소 라우트). */
  if (window.esqWebPush) return;
  var B = window.WD_BASE || '';
  var DEV = 'wd.webpush.device', LAST = 'wd.webpush.refreshed', REFRESH_MS = 6 * 3600 * 1000;

  function sget(k){ try { return localStorage.getItem(k); } catch (e) { return null; } }
  function sset(k, v){ try { localStorage.setItem(k, v); } catch (e) { /* 못 둬도 돈다 */ } }
  function sdel(k){ try { localStorage.removeItem(k); } catch (e) { /* 그대로 */ } }
  function tok(){ var el = document.querySelector('[data-token]'); return el ? el.getAttribute('data-token') || '' : ''; }
  function supported(){ return !!(window.isSecureContext && 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window); }
  function fresh(){
    var a = new Uint8Array(8), s = '', abc = 'abcdefghijklmnopqrstuvwxyz0123456789';
    (window.crypto || {}).getRandomValues ? crypto.getRandomValues(a) : a.forEach(function(_, i){ a[i] = Math.random() * 256; });
    for (var i = 0; i < a.length; i++) s += abc[a[i] % abc.length];
    return s;
  }
  function device(make){ var d = sget(DEV); if (!d && make) { d = fresh(); sset(DEV, d); } return d || ''; }
  function b64(s){
    var pad = '='.repeat((4 - (s.length % 4)) % 4), raw = atob((s + pad).replace(/-/g, '+').replace(/_/g, '/'));
    return Uint8Array.from(raw, function(c){ return c.charCodeAt(0); });
  }
  /* 그 구독이 지금 공개키로 받은 것인가 — 브라우저가 키를 안 알려 주면 그렇다고 본다 */
  function sameKey(sub, key){
    var k = sub.options && sub.options.applicationServerKey;
    if (!k) return true;
    var a = new Uint8Array(k), b = b64(key);
    return a.length === b.length && a.every(function(v, i){ return v === b[i]; });
  }
  async function post(path, fields){
    var t = tok(), body = new URLSearchParams(fields || {});
    body.set('token', t);
    var r = await fetch(B + path, {method: 'POST', headers: {'Content-Type': 'application/x-www-form-urlencoded'},
                                   body: body.toString(), credentials: 'same-origin'});
    var j = null;
    try { j = await r.json(); } catch (e) { j = null; }
    return j && typeof j === 'object' ? j : {ok: false, code: 'HTTP_' + r.status};
  }
  function reg(){ return navigator.serviceWorker.getRegistration(B + '/'); }
  async function register(icon){
    await navigator.serviceWorker.register(B + '/sw.js' + (icon ? '?icon=' + encodeURIComponent(icon) : ''), {scope: B + '/'});
    return navigator.serviceWorker.ready;
  }
  async function current(){
    var r = await reg();
    return r ? r.pushManager.getSubscription() : null;
  }
  async function putSub(sub){
    var j = await post('/webpush/subscribe', {device: device(true), sub: JSON.stringify(sub.toJSON())});
    if (!j.ok && j.code === 'DEVICE_KEY_TAKEN') {
      sset(DEV, fresh());
      j = await post('/webpush/subscribe', {device: device(true), sub: JSON.stringify(sub.toJSON())});
    }
    if (j.ok) sset(LAST, String(Date.now()));
    return j;
  }

  /* ── 화면 `/webpush` 카드와 설정 「도메인으로 열기」의 구독 끄기 걸음(이슈 #20149) — 같은 `data-wp-*` 칸을 쓰고 한 화면에 하나만 선다 ── */
  var card = document.getElementById('webpush-card') || document.getElementById('webpush-move');
  function el(sel){ return card ? card.querySelector(sel) : null; }
  function msg(t){ var m = el('[data-wp-msg]'); if (m) m.textContent = t || ''; }
  async function paint(){
    var s = el('[data-wp-state]');
    if (!s) return;
    var word, off = el('[data-wp-off]');
    if (off) {                                              /* 끄기만 있는 걸음 — 이 주소에 구독이 없으면 누를 것이 없다 */
      var had = null;
      try { had = supported() ? await current() : null; } catch (e) { had = null; }
      off.disabled = !had;
      s.textContent = had ? '이 기기는 이 주소로 알림을 받고 있다' : '이 기기는 이 주소로 알림을 받지 않는다';
      return;
    }
    if (!supported()) word = '지원 안 됨 — 이 브라우저(또는 보안 연결이 아닌 창)는 웹 푸시를 받을 수 없다';
    else if (Notification.permission === 'denied') word = '권한 거절 — 브라우저 사이트 설정에서 알림을 허용해야 한다';
    else {
      var sub = null;
      try { sub = await current(); } catch (e) { sub = null; }
      var d = device(false);
      word = sub && d ? '구독됨 · 기기 키 끝 ' + d.slice(-8) : '구독 안 됨';
    }
    s.textContent = word;
  }
  async function subscribe(){
    if (!supported()) { msg('이 브라우저는 웹 푸시를 받을 수 없다'); return; }
    if (await Notification.requestPermission() !== 'granted') { msg('알림 권한이 허용되지 않았다'); return; }
    var r = await register(card ? card.getAttribute('data-icon') || '' : '');
    var key = await fetch(B + '/webpush/key', {cache: 'no-store', credentials: 'same-origin'}).then(function(x){ return x.json(); })
      .catch(function(){ return {ok: false, code: 'NETWORK'}; });
    if (!key.ok) { msg('공개키를 못 받았다 — ' + (key.code || '?')); return; }
    var sub = await r.pushManager.getSubscription();
    if (sub && !sameKey(sub, key.publicKey)) { await sub.unsubscribe(); sub = null; }   /* 서버 키가 바뀌었다 — 옛 키 구독에는 알림이 안 온다 */
    if (!sub) sub = await r.pushManager.subscribe({userVisibleOnly: true, applicationServerKey: b64(key.publicKey)});
    var j = await putSub(sub);
    msg(j.ok ? (j.created ? '구독했다' : '구독을 갈아 끼웠다') : '구독 등록 실패 — ' + (j.code || '?'));
  }
  async function unsubscribe(){
    var d = device(false);
    if (d) {
      var j = await post('/webpush/unsubscribe', {device: d});
      if (!j.ok) { msg('서버 구독 해지 실패 — ' + (j.code || '?')); return; }
    }
    var sub = null;
    try { sub = await current(); } catch (e) { sub = null; }
    if (sub) await sub.unsubscribe();
    sdel(LAST);
    msg('해지했다');
  }
  async function testSend(){
    var j = await post('/webpush/test', {});
    msg(j.ok ? '시험 알림 접수 — eventId ' + j.eventId + ' · 받을 기기 ' + j.candidateCount
             : '시험 알림 실패 — ' + (j.status ? 'HTTP ' + j.status + ' ' : '') + (j.code || '?'));
  }
  /* 아이콘 시험 — 폰 실물 확인(이슈 #20072 판단 29 첫 일)을 USB 없이 한다. 서비스 워커 등록에서 알림을 직접 띄운다: 할 일 낱장, 안 본 4건
     카드, 본 것만 카드, 못 센 카드, 갈래 넷(답 필요·이상·결과·기록). 아이콘 주소는 서비스 워커(`web/sw.js` `look`)가 고르는 것과 같은 고정 이름이다 */
  var ICON_TESTS = [
    ['할 일 낱장', 'notif-todo-192.png', 'badge-radar-todo-96.png'],
    ['카드 — 안 본 할 일 4건', 'notif-count-4-192.png', 'badge-radar-todo-96.png'],
    ['카드 — 본 할 일만', 'notif-calm-192.png', 'badge-radar-96.png'],
    ['카드 — 할 일 수 확인 못 함', 'notif-unknown-192.png', 'badge-radar-96.png'],
    /* 갈래 넷(이슈 #20415 판 3) — 제목 머리 말 + 본문 둘째 줄. 서비스 워커를 거치지 않고 직접 띄우니 본문은 처음부터 두 줄이다 */
    ['답 필요 · 갈래 시험', 'notif-lane-ask-192.png', 'badge-radar-todo-96.png', '요지\n→ 갈 곳'],
    ['이상 · 갈래 시험', 'notif-lane-alert-192.png', 'badge-radar-96.png', '요지\n→ 갈 곳'],
    ['결과 · 갈래 시험', 'notif-lane-result-192.png', 'badge-radar-96.png', '요지\n→ 갈 곳'],
    ['기록 · 갈래 시험', 'notif-lane-log-192.png', 'badge-radar-96.png', '요지\n→ 갈 곳']];
  async function iconTest(){
    if (!supported()) { msg('이 브라우저는 알림을 띄울 수 없다'); return; }
    if (await Notification.requestPermission() !== 'granted') { msg('알림 권한이 허용되지 않았다'); return; }
    var r = await reg();
    if (!r) { msg('먼저 구독해 서비스 워커를 등록한다'); return; }
    for (var i = 0; i < ICON_TESTS.length; i++) {
      var t = ICON_TESTS[i];
      var lane = t.length > 3;      /* 갈래 시험은 제목이 머리 말로 시작해야 하니 앞에 붙이지 않는다 */
      await r.showNotification(lane ? t[0] : '아이콘 시험 ' + (i + 1) + ' · ' + t[0], {body: lane ? t[3] : t[1] + ' · ' + t[2], tag: 'wd.icontest.' + i,
        icon: B + '/assets/' + t[1], badge: B + '/assets/' + t[2], silent: true});
    }
    msg('시험 알림 ' + ICON_TESTS.length + '개를 띄웠다 — 알림 창에서 큰 아이콘과 상단 작은 아이콘을 본다');
  }
  var ACTS = {sub: subscribe, unsub: unsubscribe, test: testSend, icons: iconTest};
  function wire(){
    if (!card) return;
    card.addEventListener('click', function(e){
      var b = e.target.closest ? e.target.closest('[data-wp-act]') : null;
      var fn = b && ACTS[b.getAttribute('data-wp-act')];
      if (!fn) return;
      b.disabled = true;
      fn().catch(function(x){ msg('오류 — ' + (x && x.message || x)); })
        .then(function(){ b.disabled = false; return paint(); });
    });
    paint();
    /* 이미 등록한 기기면 지금 아이콘 주소로 다시 등록해 둔다(배포로 자산 이름이 바뀌었을 수 있다) */
    if (supported()) reg().then(function(r){ if (r) return register(card.getAttribute('data-icon') || ''); }).catch(function(){});
  }

  /* ── 어느 화면에서든 — 구독한 기기면 가끔 같은 구독을 다시 올린다 ── */
  async function refresh(){
    if (!supported() || Notification.permission !== 'granted' || !tok() || !device(false)) return;
    if (Date.now() - (+sget(LAST) || 0) < REFRESH_MS) return;
    var sub = await current();
    if (sub) await putSub(sub);
  }

  /* ── 앱을 열 때 거두기(W4) — 기기에 떠 있는 관제소 알림(표지 `n<원장 id>`·결정 장 `wd.dec.<이슈>`) 가운데 원장에서 이미 거둔 것을 닫는다.
     푸시로 거두는 길(`closeTags`)은 폰에 늦게 닿을 수 있어, 그 사이 화면을 열면 여기서 먼저 닫는다. 맨 위 카드(`wd.status`)는 늘 서 있다 —
     할 일이 없어도 「할 일 없음」으로 남으니 여기서 안 닫는다(이슈 #20072). 내 글에 온 답 카드는 대화 화면이 `seen` 으로 닫는다 ── */
  async function closeResolved(){
    if (!supported() || !tok()) return;
    var r = await reg();
    if (!r) return;
    if (r.active) r.active.postMessage({type: 'wp-flush'});      /* 폰이 못 보낸 수신·탭 기록을 지금 보낸다 */
    var shown = (await r.getNotifications()).filter(function(n){ return /^(n\d+|wd\.dec\.\d+)$/.test(n.tag || ''); });
    if (!shown.length) return;
    var j = await post('/webpush/resolved', {tags: shown.map(function(n){ return n.tag; }).join(',')});
    var done = j.ok && Array.isArray(j.tags) ? j.tags : [];
    var closed = shown.filter(function(n){ return done.indexOf(n.tag) >= 0; });
    closed.forEach(function(n){ n.close(); });
    /* 관측 한 줄 — 열 때 떠 있던 표지(`action`)와 닫은 표지(`tag`)·수 */
    var join = function(a){ return a.map(function(n){ return n.tag; }).join(','); };
    await fetch(B + '/webpush/event?' + new URLSearchParams({type: 'open', tag: join(closed), action: join(shown),
      closed: String(closed.length), t: String(Date.now())}), {cache: 'no-store', credentials: 'same-origin'});
  }

  /* ── 사람이 화면을 볼 때 본 때를 서버에 알린다(이슈 #20072 판단 9) — 안 본 할 일을 가르는 기준이다. 10초 안에는 되풀이하지 않는다.
     대화 화면(`/issues/<n>/talk`, 일반 대화는 `/talk/<n>`)이면 그 이슈 번호를 실어 그 답 카드도 바로 닫는다.
     사람 없이 실린 화면은 본 것이 아니다(`unattended`) — 켜 둔 데스크톱 창이 할 일을 모두 「봤다」로 바꾼다. 그때는 앞으로 올 때나 첫 손길에 보낸다 ── */
  var SEEN_GAP_MS = 10000, lastSeen = 0;
  async function markSeen(){
    if (!tok()) return;
    var t = Date.now();
    if (t - lastSeen < SEEN_GAP_MS) return;
    lastSeen = t;
    var m = /\/(?:issues\/(\d+)\/talk|talk\/(\d+))\/?$/.exec((window.location || {}).pathname || '');
    await post('/webpush/seen', m ? {talk: m[1] || m[2]} : {});
  }

  /* 사람 없이 실렸나 — 가려진 채 실렸거나, 간격마다 스스로 새로 고치는 화면(`/infra`·`/relay` — `ui.page(refresh=)`)이거나, 스크립트가 스스로 다시 읽은
     화면(표지 `wd.move.auto` — `web/fresh.js`·`web/mq.js`)이다. 표지는 읽기만 한다: `fresh.js` 가 `load` 뒤에 지우고 이 스크립트는 그 앞(본문 끝, 셸
     바로 뒤)에 돈다. 패널 iframe 처럼 안 지워진 낡은 표지는 주소와 「다시 읽음」 여부로 거른다.
     한 창 여러 칸의 칸이면 셸에 먼저 묻는다(`web/desk.js` `wdDesk.auto`) — 표지는 칸끼리 함께 써서 옆 칸이 덮고, 셸이 스스로 새로 읽으면 칸은 새로 연 꼴이다 */
  var AUTO = 'wd.move.auto';
  function unattended(){
    if (document.hidden || document.querySelector('meta[name="wd-refresh"],body[data-slot-refresh]')) return true;
    try {
      var d = window.parent !== window && window.parent.wdDesk, a = d && d.auto ? d.auto(window) : null;
      if (a !== null) return a;
    } catch (e) { /* 다른 출처의 틀 */ }
    try { if (sessionStorage.getItem(AUTO) !== location.pathname + location.search) return false; } catch (e) { return false; }
    var nav = null;
    try { nav = performance.getEntriesByType('navigation')[0]; } catch (e) { nav = null; }
    return !nav || nav.type === 'reload';
  }
  var TOUCH = ['pointerdown', 'keydown'];
  function looked(){
    TOUCH.forEach(function(k){ document.removeEventListener(k, looked, true); });
    markSeen().catch(function(){});
  }

  window.esqWebPush = {B: B, paint: paint, post: post, current: current, reg: reg};
  wire();
  refresh().catch(function(){});
  closeResolved().catch(function(){});
  if (unattended()) TOUCH.forEach(function(k){ document.addEventListener(k, looked, true); });
  else markSeen().catch(function(){});
  /* 설치한 앱은 대개 새로 로드되지 않고 뒤에 있던 화면이 앞으로 온다 — 그때도 「앱을 연 것」으로 보고 거둔다 */
  document.addEventListener('visibilitychange', function(){
    if (!document.hidden) { closeResolved().catch(function(){}); looked(); }
  });
})();
