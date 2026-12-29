/* 설정 「폰 앱」 카드의 「시험 알림」(이슈 #20775) — 누르면 `POST /api/app/test`(머리 `X-Watchdog-Token`, 본문 `{"id": 폰 번호}`)로 그 폰 하나에 보낸다.
   받는 서버가 받았으면 1초마다 스무 번까지 `test/got` 를 물어 「폰이 받은 때」가 바뀌었는지 본다. 폰 목록은 `appqr.js` 가 통째로 갈아 끼우므로
   누름은 카드 뿌리에서 받는다(위임). 보내고 기다리는 동안 그 단추는 눌리지 않는다. */
(function () {
  var TRIES = 20, POLL_MS = 1000;
  var root = document.querySelector('[data-app-tests]');
  if (!root) return;

  function post(url, id) {
    return fetch(url, {method: 'POST',
      headers: {'Content-Type': 'application/json', 'X-Watchdog-Token': root.getAttribute('data-token') || ''},
      body: JSON.stringify({id: id})}).then(function (r) {
        if (!r.ok) throw new Error(r.status);
        return r.json();
      });
  }

  function run(btn, row) {
    var out = row.querySelector('[data-app-test-out]'), id = +row.getAttribute('data-app-phone'), before = '', since = '', tries = 0;
    function say(text) { out.textContent = text; }
    function done(text) { say(text); btn.disabled = false; }
    function wait() {
      if (tries >= TRIES) { done('20초 안에 폰의 답이 없다. 폰에 떴으면 간 것이다'); return; }
      setTimeout(function () {
        tries++;
        post((window.WD_BASE || '') + '/api/app/test/got', id).then(function (d) {
          if (d.got !== before && d.got >= since) done('폰이 받았다');      // 앞의 알림을 받은 때가 이제 올라온 것은 아니다
          else wait();
        }, wait);                                                   // 한 번 못 물은 것으로 멈추지 않는다
      }, POLL_MS);
    }
    btn.disabled = true;
    say('보내는 중');
    post((window.WD_BASE || '') + '/api/app/test', id).then(function (d) {
      if (!d.ok) { done(d.why || '못 보냈다'); return; }
      before = d.got;
      since = d.since || '';
      say((d.way === 'server' ? '팀 서버가' : '구글이') + ' 받았다. 폰을 기다린다');
      wait();
    }, function () { done('관제소가 답하지 못했다. 잠시 뒤 다시 한다'); });
  }

  root.addEventListener('click', function (ev) {
    var btn = ev.target && ev.target.closest && ev.target.closest('[data-app-test]');
    if (!btn || btn.disabled) return;
    var row = btn.closest('[data-app-phone]');
    if (row) run(btn, row);
  });
})();
