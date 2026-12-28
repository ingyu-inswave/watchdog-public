/* 설정 「등록한 기기」 카드의 「새 기기 등록」(이슈 #20757) — 「코드 받기」를 누를 때만 `POST /api/door/code`(머리 `X-Watchdog-Token`)로 코드와 QR 을 받아
   칸에 채우고 남은 시간을 센다. 시간이 다하면 코드와 그림을 비운다 — 자리를 비운 화면에 산 코드가 남지 않게, 받은 것은 이 칸 밖에 두지 않는다.
   그림(`svg`)은 우리 서버가 만든 것이라 `innerHTML`, 나머지는 `textContent`. */
(function () {
  var root = document.querySelector('[data-door-issue]');
  if (!root) return;
  function q(s) { return root.querySelector(s); }
  var get = q('[data-door-get]'), box = q('[data-door-qr]'), shown = q('[data-door-shown]'), codeEl = q('[data-door-code]'),
      left = q('[data-door-left]'), msg = q('[data-door-msg]'), timer = null, expire = 0, busy = false;
  get.hidden = false;                                                // 카드는 단추를 `hidden` 으로 그린다 — 스크립트가 돌 때만 보인다

  function say(text) { msg.textContent = text; msg.hidden = !text; }
  function wipe() {
    if (timer !== null) { clearTimeout(timer); timer = null; }
    expire = 0;
    box.innerHTML = '';
    box.hidden = true;
    codeEl.textContent = '';
    left.textContent = '';
    shown.hidden = true;
  }
  function tick() {
    timer = null;
    var sec = Math.ceil((expire - Date.now()) / 1000);
    if (sec <= 0) {
      wipe();
      say('코드의 시간이 지났습니다. 새로 받아 주세요.');
      return;
    }
    left.textContent = (sec >= 60 ? Math.floor(sec / 60) + '분 ' : '') + (sec % 60) + '초 남음';
    timer = setTimeout(tick, 1000);
  }
  function fail(text) { busy = false; wipe(); say(text); }

  get.addEventListener('click', function () {
    if (busy) return;
    busy = true;
    say('');
    fetch((window.WD_BASE || '') + '/api/door/code', {method: 'POST', headers: {'X-Watchdog-Token': root.getAttribute('data-token') || ''}})
      .then(function (r) {
        if (r.status === 403) { fail('화면을 새로 고친 뒤 다시 해 주세요.'); return; }
        if (!r.ok) { fail('관제소가 답하지 못했습니다. 잠시 뒤 다시 해 주세요.'); return; }
        return r.json().then(function (d) {
          if (!d || typeof d.code !== 'string' || !d.code) { fail('관제소가 답하지 못했습니다. 잠시 뒤 다시 해 주세요.'); return; }
          busy = false;
          wipe();
          if (typeof d.svg === 'string' && d.svg) { box.innerHTML = d.svg; box.hidden = false; }
          codeEl.textContent = d.code.replace(/^(.{4})(.+)$/, '$1-$2');
          shown.hidden = false;
          get.textContent = '새 코드 받기';
          expire = Date.now() + (+d.ttl > 0 ? +d.ttl : 300) * 1000;
          tick();
        });
      })
      .catch(function () { fail('관제소에 닿지 않습니다.'); });
  });
})();
