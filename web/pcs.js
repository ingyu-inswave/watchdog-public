/* 현황 PC 탭(`/infra/pc`, 이슈 #20228 판 2 — 시안 2회차 결정 25·28, K6) — `pc_view.render_page` 가 그 화면에만 인라인으로 싣는다.
   - `o`(단축키를 켰을 때만): 포커스가 든 카드의 빼 두기 메뉴를 열고 첫 항목으로. 빼 둔 PC 면 「다시 쓰기」를 누른다.
   - 열린 빼 두기 메뉴에서 `1`~`4`: 그 차례의 기한으로 바로 보낸다. `↑↓`·`Esc`·바깥 누름·하나만 열림은 `web/rowmenu.js` 몫이다.
   - 메뉴가 열리면 메뉴 끝이 화면 안(폰은 하단 탭 위 — `scroll-margin-bottom`)에 들게 한다.
   - 요약·한눈 줄의 PC 이름(`a[data-jump]`)을 누르면 주소 조각으로 그 카드에 가고 포커스도 카드로 옮긴다.
   설정 화면의 「PC」 카드(`#sec-pc`, 시안 2회차 결정 25)도 같은 파일이 맡는다 — 뿌리가 `[data-pcs]` 가 아니라 그 카드이고, 카드 자리는 열린 고치기 판
   (`.pc-ed:target`)이다. 판이 열리면 포커스가 판으로 가고(`o`·`Esc` 가 판 안에서 돈다), `o` 는 그 PC 의 빼 두기 메뉴(빼 둔 PC 면 다시 쓰기),
   `c` 는 포커스가 든 줄의(없으면 열린 판에서, 판이 없으면 카드에서 보이는 첫 — 편 「구성」 줄의 것도 든다) 명령을 복사하고, `Esc` 는 판을 닫고(열린 지우기·그만 받기 확인이 있으면 그것부터) 포커스를 판을 연 링크로 돌린다. 글 칸 안·열린 메뉴 안의 `Esc` 는 건드리지 않는다.
   서버가 그린 폼만 보낸다 — 주소를 짓지 않는다. */
(function () {
  if (window._pcsTab) return; window._pcsTab = 1;
  var tab = document.querySelector('[data-pcs]');
  var root = tab || document.getElementById('sec-pc');
  if (!root) return;
  var settings = !tab;
  function editing(e) {
    var K0 = window._kb0;
    if (K0 && K0.isEdit) return K0.isEdit(e.target);
    return !!(e.target && e.target.matches && e.target.matches('input,textarea,select,[contenteditable],[contenteditable] *'));
  }
  function layered(e) {
    var t = e.target;
    return !!(t && t.closest && t.closest('[role=dialog],[aria-modal=true],.sheet'));
  }
  function letter(e) {
    var K0 = window._kb0;
    if (K0 && K0.ch) return K0.ch(e);
    return e.key && e.key.length === 1 ? e.key.toLowerCase() : '';
  }
  function items(d) { return Array.prototype.slice.call(d.querySelectorAll('.rmenu button.mi')); }
  function openMenu(d) {
    d.open = true;
    var f = items(d)[0];
    if (f) f.focus({preventScroll: true});
  }
  function cardOf(el) { return el && el.closest ? el.closest(settings ? '.pc-ed' : '.pc-card') : null; }
  function shown(el) {
    // 닫힌 `details` 속(요약 밖)은 안 보인다 — 크롬은 거기에도 상자를 남긴다
    for (var d = el && el.closest && el.closest('details:not([open])'); d; d = d.parentElement && d.parentElement.closest('details:not([open])')) {
      var s = d.querySelector('summary');
      if (!s || !s.contains(el)) return false;
    }
    return !!(el && (el.offsetParent || (el.getClientRects && el.getClientRects().length)));
  }

  // 설정 카드 — 열린 판(`:target`)과 그 판을 연 링크
  var opener = null;
  function openPanel() { return settings ? root.querySelector('.pc-ed:target') : null; }
  function focusPanel() { var p = openPanel(); if (p) p.focus({preventScroll: true}); }
  function closePanel(p) {
    var from = opener && document.contains(opener) && shown(opener) ? opener : null;
    if (!from) {
      var links = root.querySelectorAll('a[href="#' + p.id + '"]');
      for (var i = 0; i < links.length && !from; i++) if (shown(links[i])) from = links[i];
    }
    location.replace('#sec-pc');            // 기록을 더하지 않는다 — 뒤로 가기가 방금 닫은 판을 다시 열지 않게
    setTimeout(function () { if (from) from.focus(); }, 0);
  }
  if (settings) {
    root.addEventListener('click', function (e) {
      var a = e.target.closest && e.target.closest('a[href^="#pc-"]');
      if (a) opener = a;
    });
    window.addEventListener('hashchange', focusPanel);
    focusPanel();
    // 「그만」과 판 안 폼의 `#sec-pc` 링크도 Esc 처럼 기록을 더하지 않고 닫는다(뒤로 가기가 닫은 판을 다시 열지 않게)
    root.addEventListener('click', function (e) {
      var a = e.target.closest && e.target.closest('a.pc-end, .pc-ed a[href="#sec-pc"]');
      var p = a && openPanel();
      if (!p || e.defaultPrevented || e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
      e.preventDefault();
      closePanel(p);
    });
  }

  root.addEventListener('toggle', function (e) {
    var d = e.target;
    if (!d.matches || !d.matches('details.pmenu') || !d.open) return;
    var m = d.querySelector('.rmenu');
    if (m && m.scrollIntoView) requestAnimationFrame(function () { m.scrollIntoView({block: 'nearest'}); });
  }, true);

  root.addEventListener('click', function (e) {
    var a = e.target.closest && e.target.closest('a[data-jump]');
    if (!a) return;
    var t = document.getElementById((a.getAttribute('href') || '').slice(1));
    if (t) setTimeout(function () { t.focus({preventScroll: true}); }, 0);
  });

  window.addEventListener('keydown', function (e) {
    if (e.defaultPrevented || e.isComposing || e.ctrlKey || e.metaKey || e.altKey || layered(e)) return;
    var open = root.querySelector('details.pmenu[open]'), done = false;
    var panel = openPanel();
    var cls = document.body.classList;
    // 셸이 먼저 받는 `Esc`(대기 중인 `g` 취소 — `hk-g`, 힌트 모드 끝 — `hinting`)와 다른 카드의 `Esc`(머지 큐 시각 편집 등)는 건드리지 않는다:
    // 포커스가 이 카드 안이거나 어디에도 없을 때(body)만 판을 닫는다
    var at = document.activeElement;
    var mine = !at || at === document.body || root.contains(at);
    if (panel && e.key === 'Escape' && !open && !e.shiftKey && !editing(e) && mine && !cls.contains('hk-g') && !cls.contains('hinting')) {
      var del = panel.querySelector('details.pc-del[open],details.pc-stop[open]');
      if (del) { del.open = false; var sm = del.querySelector('summary'); if (sm) sm.focus(); } else closePanel(panel);
      done = true;
    } else if (open && /^[1-4]$/.test(e.key) && !e.shiftKey && !editing(e)) {
      var b = items(open)[+e.key - 1];
      if (b) { b.click(); done = true; }
    } else if (!open && !e.shiftKey && !e.repeat && !editing(e) && document.documentElement.classList.contains('hkon')
               && !cls.contains('hk-g') && !cls.contains('hinting') && letter(e) === 'o') {
      var c = cardOf(document.activeElement);
      if (c) {
        var on = c.querySelector('button[data-on]');
        if (on) on.click();
        else { var d = c.querySelector('details.pmenu'); if (d) openMenu(d); }
        done = true;
      }
    } else if (settings && mine && !open && !e.shiftKey && !e.repeat && !editing(e) && document.documentElement.classList.contains('hkon')
               && !cls.contains('hk-g') && !cls.contains('hinting') && letter(e) === 'c') {
      var li = at && at.closest && at.closest('li'), cp = li && li.querySelector('.pc-copy');
      if (!cp || !shown(cp)) cp = Array.prototype.filter.call((panel || root).querySelectorAll('.pc-copy'), shown)[0];
      if (cp) { cp.focus(); copy(cp); done = true; }          // 무엇이 담겼는지 보이게 그 줄까지 민다
    }
    if (done) { e.preventDefault(); e.stopImmediatePropagation(); }
  }, true);

  // 명령 복사 — 클립보드에 담기만 한다. 못 담으면 명령을 골라 두어 사람이 복사하게 한다
  function copy(b) {
    var name = b.getAttribute('data-name') || b.getAttribute('aria-label');
    b.setAttribute('data-name', name);
    function said(good) {
      var ic = b.querySelector('.msr');
      b.classList.toggle('done', good);
      if (ic) ic.textContent = good ? 'check' : 'content_copy';
      b.setAttribute('aria-label', good ? '복사함' : name);
      if (good) setTimeout(function () { said(false); }, 2000);
    }
    function pick() {
      var code = b.parentNode.querySelector('code'), r = document.createRange(), s = window.getSelection();
      r.selectNodeContents(code); s.removeAllRanges(); s.addRange(r);
    }
    var p;
    try { p = navigator.clipboard.writeText(b.getAttribute('data-copy')); } catch (x) { p = Promise.reject(x); }
    p.then(function () { said(true); }, pick);
  }
  root.addEventListener('click', function (e) {
    var b = e.target.closest && e.target.closest('.pc-copy');
    if (b) copy(b);
  });

  // 「구성」 줄(이슈 #20676 판 8) — `/settings#pc-conf` 는 줄을 펴고 거기로 간다. 옮기는 중(`data-busy`)에는 설정 화면을 다시 받아 그 줄만 간다.
  // 콘솔이 꺼진 동안은 못 받았다는 한 줄을 적고 계속 묻고, 옮기기가 끝난 쪽을 받으면 화면째 새로 받는다
  var conf = document.getElementById('pc-conf');
  if (conf) {
    var openConf = function () {
      var d = location.hash === '#pc-conf' && conf.querySelector('details');
      if (d) { d.open = true; conf.scrollIntoView({block: 'start'}); }
    };
    window.addEventListener('hashchange', openConf);
    openConf();
    var src = conf.getAttribute('data-busy'), turns = 600;          // 5초마다 50분 — 기다림 30분과 옮기기 10분을 넘는다
    var lost = function (yes) {
      var box = conf.querySelector('.in'), at = conf.querySelector('.pc-lost');
      if (yes && !at && box) {
        at = document.createElement('p'); at.className = 'mu pc-lost'; at.setAttribute('role', 'status');
        at.textContent = '답이 끊겼다. 옮기는 동안은 이렇다 — 끝나면 같은 주소로 열린다.';
        box.appendChild(at);
      } else if (!yes && at) at.remove();
    };
    var ask = function () {
      if (turns-- <= 0 || !document.contains(conf)) return;
      setTimeout(function () {
        fetch(src, {credentials: 'same-origin', cache: 'no-store'}).then(function (r) {
          if (!r.ok) throw new Error(r.status);
          return r.text();
        }).then(function (h) {
          var next = new DOMParser().parseFromString(h, 'text/html').getElementById('pc-conf');
          if (!next || !next.hasAttribute('data-busy')) { location.reload(); return; }
          conf.querySelector('summary').innerHTML = next.querySelector('summary').innerHTML;
          conf.querySelector('.in').innerHTML = next.querySelector('.in').innerHTML;
          ask();
        }).catch(function () { lost(true); ask(); });
      }, 5000);
    };
    if (src) ask();
  }

  // 점검 칸(이슈 #20730) — 도는 동안(`data-busy`) 서버가 그린 조각을 다시 받아 속만 바꾼다. 2분이 지나면 그만 묻는다(「다시 보기」 링크가 남는다)
  Array.prototype.forEach.call(root.querySelectorAll('[data-pcck]'), function (box) {
    var left = 80;
    function again() {
      if (!box.querySelector('[data-busy]') || left-- <= 0 || !document.contains(box)) return;
      setTimeout(function () {
        fetch(box.getAttribute('data-pcck'), {credentials: 'same-origin', cache: 'no-store'}).then(function (r) {
          return r.ok ? r.text() : null;
        }).then(function (h) { if (h && h.indexOf('data-busy') < 0) box.innerHTML = h; }).catch(function () {}).then(again);
      }, 1500);
    }
    again();
  });

  // 빼 두기·다시 쓰기 뒤 `/infra/pc#pc-<이름>` 으로 다시 그린 쪽 — 그 카드로 포커스(스크롤은 브라우저가 이미 했다)
  if (!settings) {
    var h = (location.hash || '').slice(1);
    var c = h.indexOf('pc-') === 0 && document.getElementById(h);
    if (c && c.matches('.pc-card')) c.focus({preventScroll: true});
  }
})();
