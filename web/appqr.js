/* 설정 「폰 앱」 카드의 「폰 잇기」(이슈 #20594 판 2, 장면 12) — 「QR 띄우기」를 누르면 `POST /api/app/qr`(머리 `X-Watchdog-Token`)로 그림·코드·주소·확인 글자를 한 벌 받아
   카드의 닫힌 칸에 채운다. 코드는 `ttl`(60초) 뒤에 죽으므로 남은 초를 세다가 0 이 되면 새로 받는다 — 단 다섯 번만 바꾸고 멈추고 「새 그림 띄우기」를 준다
   (자리를 비운 채 코드가 끝없이 나지 않게 하는 막이다). 접거나 화면이 안 보이면(`document.hidden`) 시계도 다시 받기도 멈춘다. 돌아오면 이어 가고,
   그새 코드가 죽었으면 그것이 한 번 바꾸는 것이다.
   코드가 쓰였는지는 서버가 안 알려 준다 — 카드의 폰 목록으로 안다. 코드가 산 동안 10초마다 이 화면(`location.href`)을 다시 읽어 폰 줄(`[data-app-phone]`)이 늘었으면
   「<폰 이름> 를 이었다」로 바꾸고 칸을 접는다(폰 목록과 「폰 알림」 줄도 새 것으로 간다).
   비밀(그림·코드·주소)은 이 칸 밖에 두지 않는다 — 접거나 멈추면 칸을 비운다. 그림(`svg`)은 우리 서버가 만든 것이라 `innerHTML`, 나머지는 `textContent`. */
(function () {
  var SWAPS = 5, POLL_MS = 10000, TICK_MS = 1000;
  var root = document.querySelector('[data-app-join]');
  if (!root) return;
  function q(s) { return root.querySelector(s); }
  var openBtn = q('[data-app-open]'), panel = q('[data-app-panel]'), box = q('[data-app-qr]'), clock = q('[data-app-clock]'),
      urlEl = q('[data-app-url]'), codeEl = q('[data-app-code]'), printEl = q('[data-app-print]'), msg = q('[data-app-msg]'),
      fix = q('[data-app-fix]'), again = q('[data-app-again]'), closeBtn = q('[data-app-close]');
  if (!openBtn || !panel) return;
  openBtn.hidden = false;                                              // 카드는 단추를 `hidden` 으로 그린다 — 스크립트가 돌 때만 보인다
  var st = {open: false, swaps: 0, expire: 0, gen: 0, tick: null, poll: null, known: []};

  function setTimer(k, fn, ms) { clear(k); st[k] = setTimeout(fn, ms); }
  function clear(k) { if (st[k] !== null) { clearTimeout(st[k]); st[k] = null; } }
  function phoneIds(scope) {
    var out = [], els = scope.querySelectorAll('[data-app-phone]');
    for (var i = 0; i < els.length; i++) out.push(els[i].getAttribute('data-app-phone'));
    return out;
  }
  function group(code) { return String(code).replace(/(.{4})(?=.)/g, '$1 '); }
  function say(text, opts) {
    opts = opts || {};
    msg.textContent = text;
    msg.hidden = !text;
    if (fix) fix.hidden = !opts.fix;
    again.hidden = !opts.again;
  }
  function wipe() {
    box.innerHTML = '';
    urlEl.textContent = '';
    codeEl.textContent = '';
    printEl.textContent = '';
    clock.textContent = '';
    st.expire = 0;
  }
  /* 돌고 있는 것을 모두 세운다 — 칸의 내용은 그대로 둔다 */
  function halt() { st.gen++; clear('tick'); clear('poll'); }
  function stop(text, opts) { halt(); wipe(); say(text, opts); }

  function open() {
    st.open = true;
    st.swaps = 0;
    st.known = phoneIds(document);
    openBtn.setAttribute('aria-expanded', 'true');
    var was = document.querySelector('[data-app-done]');
    if (was) was.hidden = true;                                       // 앞 폰을 이었다는 줄은 새 그림 위에 남기지 않는다
    panel.hidden = false;
    say('', {});
    fetchQr();
  }
  function close(toButton) {
    st.open = false;
    halt();
    wipe();
    say('', {});
    panel.hidden = true;
    openBtn.setAttribute('aria-expanded', 'false');
    if (toButton) openBtn.focus();
  }

  function fetchQr() {
    var gen = ++st.gen, tok = root.getAttribute('data-token') || '';
    clear('tick');
    clock.textContent = '';
    fetch((window.WD_BASE || '') + '/api/app/qr', {method: 'POST', headers: {'X-Watchdog-Token': tok}}).then(function (r) {
      if (gen !== st.gen) return;
      if (r.status === 403) { stop('화면을 새로 고친다'); return; }
      if (r.status === 409) {
        return r.json().then(function (d) {
          if (gen !== st.gen) return;
          var why = d && typeof d.error === 'string' ? root.getAttribute('data-why-' + d.error) : null;
          stop(why || (d && typeof d.message === 'string' && d.message) || '이 관제소는 지금 폰을 이을 수 없다', {fix: true});
        }, function () { if (gen === st.gen) stop('이 관제소는 지금 폰을 이을 수 없다', {fix: true}); });
      }
      if (!r.ok) { stop('관제소가 답하지 못했다. 잠시 뒤 다시 한다', {again: true}); return; }
      return r.json().then(function (d) {
        if (gen !== st.gen) return;
        if (!d || typeof d.code !== 'string' || typeof d.svg !== 'string' || !d.code) { stop('관제소가 답하지 못했다. 잠시 뒤 다시 한다', {again: true}); return; }
        box.innerHTML = d.svg;
        urlEl.textContent = typeof d.url === 'string' ? d.url : '';
        codeEl.textContent = group(d.code);
        printEl.textContent = typeof d.print === 'string' ? d.print : '';
        st.expire = Date.now() + (+d.ttl > 0 ? +d.ttl : 60) * 1000;
        say('', {});
        if (document.hidden) return;                       // 안 보이는 동안은 시계도 확인도 멈춰 있다 — 돌아오면 `resume` 이 잇는다
        tick();
        setTimer('poll', poll, POLL_MS);
      }, function () { if (gen === st.gen) stop('관제소가 답하지 못했다. 잠시 뒤 다시 한다', {again: true}); });
    }, function () {
      if (gen === st.gen) stop('관제소에 안 닿는다', {again: true});
    }).catch(function () {
      if (gen === st.gen) stop('관제소가 답하지 못했다. 잠시 뒤 다시 한다', {again: true});
    });
  }

  /* 남은 초를 센다. 0 이 되면 새 그림 — 다섯 번까지만 */
  function tick() {
    var left = Math.ceil((st.expire - Date.now()) / 1000);
    if (left > 0) {
      clock.textContent = left + '초 뒤 새 그림으로 바뀐다';
      setTimer('tick', tick, TICK_MS);
      return;
    }
    if (st.swaps < SWAPS) { st.swaps++; fetchQr(); return; }
    stop('새 그림을 다섯 번 바꾸고 멈췄다. 더 필요하면 새 그림을 띄운다', {again: true});
  }

  /* 카드를 다시 읽어 폰이 늘었나 본다 — 코드가 쓰였는지 아는 길은 이것뿐이다 */
  function poll() {
    st.poll = null;
    if (!st.open || document.hidden || st.expire <= Date.now()) return;
    var gen = st.gen;
    fetch(location.href, {credentials: 'same-origin'}).then(function (r) {
      if (!r.ok) throw new Error(r.status);
      return r.text();
    }).then(function (h) {
      if (gen !== st.gen) return;
      var doc = new window.DOMParser().parseFromString(h, 'text/html'), now = doc.querySelector('[data-app-phones]');
      if (now) {
        var ids = phoneIds(now), fresh = null, i;
        for (i = 0; i < ids.length && !fresh; i++) if (st.known.indexOf(ids[i]) < 0) fresh = ids[i];
        if (fresh !== null) { linked(doc, now, fresh); return; }
      }
      setTimer('poll', poll, POLL_MS);
    }).catch(function () {
      if (gen === st.gen) setTimer('poll', poll, POLL_MS);              // 한 번 못 읽은 것으로 멈추지 않는다 — 코드는 아직 산다
    });
  }
  function linked(doc, now, id) {
    var row = now.querySelector('[data-app-phone="' + id + '"]'), nm = row && row.querySelector('.app-nm'),
        name = (nm && nm.textContent) || '폰', done = document.querySelector('[data-app-done]'),
        text = document.querySelector('[data-app-done-text]'), cur = document.querySelector('[data-app-phones]'),
        push = document.querySelector('[data-app-push]'), push2 = doc.querySelector('[data-app-push]'),
        inside = panel.contains && panel.contains(document.activeElement);
    if (cur) cur.innerHTML = now.innerHTML;
    if (push && push2) push.innerHTML = push2.innerHTML;
    st.known = phoneIds(document);
    close(false);
    if (text) text.textContent = name + ' 를 이었다. 이제 폰에서 쓴다';
    if (done) done.hidden = false;
    if (inside) openBtn.focus();
  }

  /* 화면이 안 보이면 멈추고, 돌아오면 잇는다 */
  function visible() {
    if (!st.open) return;
    if (document.hidden) { clear('tick'); clear('poll'); return; }
    if (st.expire) { tick(); if (st.expire > Date.now()) setTimer('poll', poll, POLL_MS); }
  }
  document.addEventListener('visibilitychange', visible);

  openBtn.addEventListener('click', function () { if (st.open) close(true); else open(); });
  closeBtn.addEventListener('click', function () { close(true); });
  again.addEventListener('click', function () { st.swaps = 0; say('', {}); fetchQr(); });
})();
