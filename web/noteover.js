(function(){
  /* 알림 판(이슈 #20043) — 알림을 누르면 서비스 워커(`web/sw.js` `openUrl`)가 보던 창을 옮기지 않고 앞으로 가져온 뒤 이 스크립트에
     주소를 건넨다. 알림이 여는 화면(승인·결정·리포트 등)을 그 쪽 위에 덮는 `<dialog>` 안 iframe 으로 띄워, 닫으면 보던 화면이 스크롤과
     쓰던 글까지 그대로다. 띄운 뒤에만 `true` 로 답한다 — 답이 없으면 워커가 종전대로 창을 옮긴다.
     - 같은 출처·같은 접두 안 주소만 받는다. 받은 주소(승인 키가 들 수 있다)는 iframe `src` 말고는 어디에도 두지 않는다.
     - 판이 열린 채 다른 알림을 누르면 위에 한 장 더 쌓는다 — 먼저 판에서 쓰던 답을 잃지 않는다. 맨 위 판이 그 화면 그대로면 둔다.
     - 판 안 화면은 `chrome=0`(메뉴 없는 꼴)이다. 보던 쪽이 그 이슈의 대화 면이면 판을 걷고 그 쪽의 결정 카드를 편다(쓰던 글 칸이 둘이 되지 않게).
     - 닫는 길은 단추, Esc, 뒤로 가기, 판 안 대화 면의 [‹](`shut`)다. 브라우저는 포커스가 든 창에만 닫기 신호를 주어, 판 안을 만진 뒤의 뒤로 가기는
       `<dialog>` 에 안 온다 — 그래서 방문 기록을 한 칸 쌓아 `popstate` 로 닫는다. 판 안에서 답을 보내면 기록이 더 쌓이므로 걷을 때는 한 칸
       뒤로가 아니라 열기 전 자리(Navigation API 열쇠)로 간다. 우리 몫 `popstate` 는 시트·덮개의 처리기에 넘기지 않는다.
     - 판 안에서 답이 받아지면(결정 카드를 다 답했다 `web/deccard.js`, 승인 화면이 답을 받았다 `permask.py` `data-answered`) 그 화면이 잠깐
       「답했다」를 보인 뒤 판을 저절로 걷고 밑 화면에 같은 말을 토스트로 남긴다(이슈 #20325). 답이 실패했거나 이미 답한 것이면 표지가 없어
       판이 남고 그 화면이 까닭을 말한다. 읽기만 하는 화면(리포트 등)은 알리지 않으니 닫히지 않는다. 걷는 길은 닫기 단추와 같은 `close` 다.
     - 스스로 새로 고치는 화면(`<meta name=wd-refresh>`, web/fresh.js)에는 안 덮는다 — 답하는 중에 판이 사라진다. 글 칸이 없는 현황 화면이라 옮겨도 된다.
     열린 `<dialog>` 는 `web/fresh.js`·`web/mq.js` 가 바쁜 화면으로 보아 밑의 쪽을 다시 받지 않고, `web/keys.js` 도 쉰다. */
  var B = window.WD_BASE || '';
  /* 덮을 수 있는 주소면 iframe 이 열 주소, 아니면 '' */
  function inner(url, here){
    var u, h = new URL(here);
    try { u = new URL(url, here); } catch (e) { return ''; }
    if (u.origin !== h.origin || (u.pathname + '/').indexOf(B + '/') !== 0) return '';
    u.searchParams.set('chrome', '0');
    return u.href;
  }
  var stack = [], skip = 0;      /* 열린 판들 {d, f, src, at, base, own, done}, 우리가 일으킨 popstate 수 */
  /* 판이 열린 동안 밑 화면 위쪽에 줄이 끼면(「새 변경 있음」 web/fresh.js) 브라우저 스크롤 고정이 보던 자리를 지킨다. 그런데 판을 걷으며 열기 전
     기록 칸으로 돌아가면 브라우저가 그 칸에 적어 둔 옛 스크롤 값을 되살려 보던 자리가 줄 높이만큼 밀린다(이슈 #20327). 그래서 판을 여는 동안
     열기 전 칸의 스크롤 되살리기를 끄고, 판이 다 걷히면 원래 값으로 돌린다 — 되살리기 방식은 기록 칸마다 따로 적힌다 */
  var sr0 = null;
  function keepScroll(){ if (sr0 === null) { sr0 = history.scrollRestoration; history.scrollRestoration = 'manual'; } }
  function giveScroll(){ if (!stack.length && sr0 !== null) { history.scrollRestoration = sr0; sr0 = null; } }
  var DONE_MS = 1500;      /* 판 안 「답했다」를 보이는 시간 */
  /* 밑 화면 토스트가 서 있는 시간은 공용 손맛 모듈 `esqFeel.K.note`(web/feel.js) 한 곳이다 — 모듈 없는 대역(node 시험)에서만 같은 값으로 물러선다 */
  function noteMs(){ var f = window.esqFeel; return f ? f.K.note : 4000; }
  function top(){ return stack[stack.length - 1]; }
  function at(){ var n = window.navigation; return n && n.currentEntry ? n.currentEntry.key : ''; }
  function href(o){ try { return o.f.contentWindow.location.href; } catch (e) { return ''; } }
  /* 걷는다 — `<dialog>` 의 close 하나로 모인다. 쌓은 기록 칸에 서 있으면 열기 전 자리로 간다 */
  function gone(o){
    var i = stack.indexOf(o);
    if (i < 0) return;
    stack.splice(i, 1);
    var back = o.own && at() === o.own;
    o.d.remove();
    if (back) { skip++; return window.navigation.traverseTo(o.base).finished.catch(function(){ skip = 0; }).then(giveScroll); }
    giveScroll();
  }
  /* 그 iframe 창을 든 판을 닫는다 — 판 안 화면의 「뒤로」가 부른다. 판 안이 아니면 false */
  function shut(win){
    var o = stack.filter(function(x){ return x.f.contentWindow === win; })[0];
    if (!o) return false;
    o.d.close();
    return true;
  }
  /* 판 안 화면이 「답이 받아졌다」고 알린다 — 잠깐 두었다가 판을 걷고 밑 화면에 토스트(`text`). 맨 위 판만 걷는다(밑에 깔린 판을 먼저 걷으면
     위 판의 기록 칸이 엉킨다). 판 안이 아니거나 이미 걷는 중이면 false */
  function answered(win, text){
    var o = stack.filter(function(x){ return x.f.contentWindow === win; })[0];
    if (!o || o.done || o !== top()) return false;
    o.done = setTimeout(function(){
      if (stack.indexOf(o) < 0) return;            /* 그사이 사람이 닫았다 */
      o.d.close();
      var S = window.esqSwipe;
      if (text && S && S.toast) S.toast(String(text), null, null, null, noteMs());
    }, DONE_MS);
    return true;
  }
  function onload(o){
    var doc, win = o.f.contentWindow;
    try { doc = o.f.contentDocument; if (!doc) return; } catch (e) { return; }      /* 다른 출처로 간 판 — 손대지 않는다 */
    if (!o.at) {
      o.at = href(o);
      var u = new URL(o.at, location.href);
      if (/\/talk$/.test(u.pathname) && u.pathname === location.pathname && u.hash) {
        stack.splice(stack.indexOf(o), 1); o.d.remove();
        Promise.resolve(o.own && at() === o.own && (skip++, window.navigation.traverseTo(o.base).finished)).catch(function(){ skip = 0; }).then(function(){
          if (location.hash === u.hash) window.dispatchEvent(new Event('hashchange')); else location.hash = u.hash;
        });
        return;
      }
    }
    /* 승인 화면의 「이슈 대화로」 링크도 판 안에서는 메뉴 없는 꼴로 연다(셸 화면은 `panel.js` 가 한다) */
    /* 승인 화면에서 답이 받아진 쪽 — 판 안에서 넘어온 쪽일 때만(처음 연 쪽이 이미 답한 요청이면 사람이 읽으러 온 것이다) */
    var got = doc.querySelector('main[data-perm][data-answered]');
    if (got && href(o) !== o.at) { var h = doc.querySelector('h1'); answered(win, h ? h.textContent : '답했다'); }
    if (doc.querySelector('[data-perm]')) doc.querySelectorAll('a[href]').forEach(function(a){ a.href = inner(a.href, location.href) || a.href; });
    /* 판 안 Esc — 그 화면이 안 쓴 것만. 글이 든 칸에서는 칸만 벗어나고 한 번 더 누르면 닫는다 */
    win.addEventListener('keydown', function(e){
      if (e.key !== 'Escape' || e.defaultPrevented || doc.querySelector('dialog[open]')) return;
      var t = doc.activeElement;
      if (t && t.value && /^(TEXTAREA|INPUT)$/.test(t.tagName) && !/^(button|submit|radio|checkbox)$/.test(t.type)) { t.blur(); return; }
      o.d.close();
    });
  }
  function open(url){
    var src = inner(url, location.href), o = top();
    if (!src || document.querySelector('meta[name="wd-refresh"]')) return false;
    if (o && o.src === src && (!o.at || href(o) === o.at)) return true;
    var d = document.createElement('dialog');
    if (!d.showModal) return false;
    d.className = 'nover';
    d.setAttribute('aria-label', '알림에서 연 화면');
    var b = document.createElement('button'), f = document.createElement('iframe');
    b.type = 'button'; b.className = 'btn nover-x'; b.textContent = '닫고 보던 화면으로';
    f.title = '알림에서 연 화면';
    f.setAttribute('src', src);
    o = {d: d, f: f, src: src, at: '', base: at(), own: ''};
    b.addEventListener('click', function(){ d.close(); });
    d.addEventListener('close', function(){ gone(o); });
    f.addEventListener('load', function(){ onload(o); });
    d.appendChild(b); d.appendChild(f);
    document.body.appendChild(d);
    d.showModal();
    stack.push(o);
    if (o.base) { keepScroll(); history.pushState(history.state, ''); o.own = at(); }
    return true;
  }
  /* 그 iframe 창을 든 판이 있나 — 판 안 화면이 Esc 를 판에 넘길지 정할 때 읽는다(web/stageback.js `inOver`, 이슈 #20252 판 4) */
  function has(win){ return stack.some(function(x){ return x.f.contentWindow === win; }); }
  window.esqNoteOver = {inner: inner, shut: shut, answered: answered, has: has};
  if (typeof document === 'undefined' || window.top !== window) return;      /* node 시험 · 판 안 화면 */
  window.addEventListener('popstate', function(e){
    if (skip) { skip--; e.stopImmediatePropagation(); return; }
    var o = top();
    if (!o || !o.own || at() === o.own) return;
    e.stopImmediatePropagation();
    o.d.close();
  }, true);
  if (!navigator.serviceWorker) return;
  /* 마지막으로 보던 창을 워커에 알린다 — 창이 여럿이면 그 창에 덮는다 */
  function seen(){
    var c = navigator.serviceWorker.controller;
    if (c && document.visibilityState === 'visible' && document.hasFocus()) c.postMessage({type: 'wd-seen'});
  }
  window.addEventListener('focus', seen);
  window.addEventListener('pageshow', seen);
  navigator.serviceWorker.addEventListener('message', function(e){
    if (!e.data || e.data.type !== 'wd-over' || !e.ports[0]) return;
    var ok = false;
    try { ok = open(String(e.data.url || '')); } catch (x) { ok = false; }
    e.ports[0].postMessage(ok);
  });
})();
