/* 목록 화면의 필터 엔진(이슈 #20485 6-1 판 2, 시안 판단 4·56·57·60) — 할 일·결정·맡길 거리·머지 큐 전부 보기·관전·일정이 공용 칸
   (web/filterbox.js)과 착지(web/landing.js) 뒤에 인라인으로 싣는다(`ui.ROWFIND_SCRIPTS`). 화면은 속성만 단다 — 칸은 `ui.row_find_bar`,
   목록 뿌리는 `[data-wd-rows]`(쪽에 하나), 행은 `ui.find_attrs`(`data-title`·`data-ids`·`data-at`).
   - 안 맞은 행에 `data-wd-fout` 을 단다. 화면이 쓰는 `hidden` 과 행 동작은 건드리지 않는다. 수는 맞은 행의 서로 다른 `data-at`(없으면
     `data-title`) 수다 — 표와 폰 목록에 두 벌로 서는 행은 1건이다. `[data-wd-fgroup]` 은 설 행이 없으면 함께 숨고, 거르는 동안 뿌리에
     `data-wd-filtering` 이 선다(화면 CSS 가 접은 행을 펴는 데 쓴다). `details[data-wd-fgroup]`(접이)은 거르는 동안 맞은 행이 들었으면
     열리고, 글을 지우면 처음 열림으로 돌아간다(닫힌 접이 안 맞은 행은 수에만 들고 안 보이던 결함).
   - 뿌리 안의 행이 바뀌면(늦게 온 조각·갱신) 글이 있을 때 다시 거른다. 행이 든 바뀜만 본다 — 칸이 뿌리 안에 서는 화면에서 칸 안 수·0건 줄
     글이 바뀐 것까지 보면 끝없이 돈다. 뿌리째 새로 선 화면(`wd:regrown`, web/fresh.js)은 새 칸·새 뿌리에 다시 붙인다.
   - 뿌리에 `data-wd-paged` 가 있으면 나눠 싣는 목록이다(공용 `paged`). 지금 쪽 주소의 `q` 만 바꿔 쪽을 받아 그 안의 뿌리 안쪽으로
     갈아 끼운다. 글을 고치면 옛 목록의 자리인 `page`·`at` 은 주소에서 뗀다(걸러 짧아진 목록의 첫 쪽부터 본다).
   - 착지 — 주소 `at` 의 행을 필터와 상관없이 보이고(`data-wd-keep`) 표시·초점을 준다. 검색 창은 이름 색인으로, 이 화면은 낱말로 맞춰 둘이
     갈릴 수 있어서다. 초점이 그 행이나 칸으로 떠나면 뗀다. 행이 늦게 오면 그때 닿는다(사람이 이미 다른 자리에 초점을 두었으면 안 옮긴다).
     해시가 `#find` 면 칸에 초점을 준다.
   주소는 지금 쪽 주소에서 만든다 — 콘솔 경로 글자가 없다. 두 번 실려도 한 벌이다. */
(function(){
  var F = window.wdFilter;
  if (!F || window._wdRowFind) return;
  window._wdRowFind = true;
  var SEL = '[data-wd-rows]', FAIL = '목록을 받지 못했다 — 글을 고치면 다시 받는다', pin = '', landed = false;
  try { pin = new URLSearchParams(location.search).get('at') || ''; } catch (_) { /* 착지만 없다 */ }

  function root(){ return document.querySelector(SEL); }
  function each(list, f){ Array.prototype.forEach.call(list || [], f); }
  function some(list, f){ return Array.prototype.some.call(list || [], f); }
  function rows(box){ return box ? box.querySelectorAll('[data-title]') : []; }
  function flag(x, name, on){ if (on) x.setAttribute(name, ''); else x.removeAttribute(name); }
  function out(x){ return x.hasAttribute('data-wd-fout'); }
  /* 접이의 처음 열림 — 접이가 갈려 끼워져도(조각 갱신) 남도록 열쇠(`data-keep-tab`, 없으면 차례)로 둔다 */
  var open0 = {};
  function fold(g, i, q, hit){
    var k = g.getAttribute('data-keep-tab') || '#' + i;
    if (q) {
      if (!(k in open0)) open0[k] = g.open;
      if (hit) g.open = true;
    } else if (k in open0) {
      g.open = open0[k];
      delete open0[k];
    }
  }

  /* 숨긴 행은 제출에도 빠진다 — 거르는 동안 숨은 행 안의 입력(`input`·`select`·`textarea`)과, 다른 자리에 서서 그 행을 가리키는 입력
     (`data-wd-for="<행 열쇠>"` — 한 폼이 여러 행의 id 를 싣는 「모두 했다」)을 `disabled` 로 막고(우리가 막은 것만 `data-wd-fdis`),
     글을 지우면 되돌린다. 행이 없으면(쪽 밖) 가린 것으로 세지 않는다. */
  var CTL = ['input', 'select', 'textarea'];
  function guard(r, shown, known){
    each(r.querySelectorAll('[data-wd-fdis]'), function(c){ c.disabled = false; c.removeAttribute('data-wd-fdis'); });
    each(r.querySelectorAll('form[data-wd-bulk]'), function(f){ f.removeAttribute('data-wd-fout'); });   /* 아래에서 다시 센다 — 지난 숨김이 입력을 막지 않게 */
    function stop(c){ if (!c.disabled) { c.disabled = true; c.setAttribute('data-wd-fdis', ''); } }
    each(r.querySelectorAll('[data-wd-fout]'), function(g){ CTL.forEach(function(t){ each(g.querySelectorAll(t), stop); }); });
    each(r.querySelectorAll('[data-wd-for]'), function(c){
      var k = c.getAttribute('data-wd-for');
      if (known[k] && !shown[k]) stop(c);
    });
    /* 한 폼이 싣는 수 — 보이는 행 몫만 세고(수 글 `data-wd-n`), 둘 미만이면 폼째 숨는다(거르는 동안만) */
    each(r.querySelectorAll('form[data-wd-bulk]'), function(f){
      var n = 0;
      each(f.querySelectorAll('[data-wd-for]'), function(c){ if (!c.hasAttribute('data-wd-fdis')) n++; });
      each(f.querySelectorAll('[data-wd-n]'), function(e){ e.textContent = String(n); });
      flag(f, 'data-wd-fout', r.hasAttribute('data-wd-filtering') && n < 2);
    });
  }

  /* 화면 행을 거르는 바탕 엔진 */
  var base = {
    apply: function(q){
      var r = root(), seen = {}, n = 0, shown = {}, known = {};
      each(rows(r), function(x){
        var at = x.getAttribute('data-at') || '', title = x.getAttribute('data-title');
        var ok = !q || F.match(q, (x.getAttribute('data-ids') || '').split(' ').filter(Boolean), title), keep = !!pin && at === pin;
        flag(x, 'data-wd-keep', keep);
        flag(x, 'data-wd-fout', !ok && !keep);
        if (at) { known[at] = 1; if (ok || keep) shown[at] = 1; }
        var k = '=' + (at || title);
        if (ok && !seen[k]) { seen[k] = 1; n++; }
      });
      if (r) {
        var folds = 0;
        each(r.querySelectorAll('[data-wd-fgroup]'), function(g){
          var hit = some(rows(g), function(x){ return !out(x); });
          flag(g, 'data-wd-fout', !!q && !hit);
          if (g.tagName === 'DETAILS') fold(g, folds++, q, hit);
        });
        flag(r, 'data-wd-filtering', !!q);
        guard(r, shown, known);
      }
      return {n: n};
    },
    shown: function(){ return Array.prototype.filter.call(rows(root()), function(x){ return !out(x) && !x.hidden; }); },
    names: function(){
      var els = [];
      base.shown().forEach(function(x){
        var ns = x.querySelectorAll('[data-wd-name]');
        if (ns.length) each(ns, function(e){ els.push(e); }); else els.push(x);
      });
      return els;
    },
    top: function(){
      var x = base.shown()[0], a = !x ? null : x.matches('a[href]') ? x : x.querySelector('a[href]');
      return a ? a.getAttribute('href') : null;
    }
  };

  function engine(inp){
    var q0 = inp.value.trim(), line = null;
    function addr(q){
      var u = F.withQ(location.pathname + location.search, q), i = u.indexOf('?');
      if (q === q0 || i < 0) return u;
      var ps = u.slice(i + 1).split('&').filter(function(p){ return !/^(at|page)(=|$)/.test(p); });
      return u.slice(0, i) + (ps.length ? '?' + ps.join('&') : '');
    }
    function now(q){ return inp.value.trim() === q; }
    /* 실패 한 줄 — 앞 목록은 그대로 두고 뿌리 바로 앞에 세운다(안 맞은 목록의 0건은 공용 모듈이 말하지 않는다) */
    function fail(on){
      var r = root();
      if (on && !line && r) {
        line = document.createElement('p');
        line.setAttribute('class', 'meta');
        line.setAttribute('role', 'status');
        line.setAttribute('data-wd-ferr', '');
        line.textContent = FAIL;
        r.parentNode.insertBefore(line, r);
      } else if (!on && line) {
        if (line.parentNode) line.parentNode.removeChild(line);
        line = null;
      }
    }
    function load(q){
      return fetch(addr(q), {credentials: 'same-origin'})
        .then(function(res){ if (!res.ok) throw new Error(res.status); return res.text(); })
        .then(function(t){
          var box = document.createElement('template');
          box.innerHTML = t;
          var got = box.content.querySelector(SEL), m = got ? got.querySelector('[data-wd-total]') : null, r = root();
          if (!m || !r) throw new Error('목록 없음');          /* 다른 쪽이 200 으로 왔다 — 목록을 덮지 않는다 */
          if (!now(m.getAttribute('data-q') || '')) return;    /* 그 사이 글을 고쳤다 — 늦게 온 옛 답은 버린다 */
          var K = window._focusKeep, fk = K && K.key(r);
          r.innerHTML = got.innerHTML;
          if (fk) K.restore(r, fk);
          fail(false);
          /* 화면 스크립트가 행에 칠한 것(머지 큐의 고른 행)은 새 행에 없다 — 다시 칠하라고 알린다 */
          try { document.dispatchEvent(new CustomEvent('wd:refilled')); } catch (_) {}
        })
        .catch(function(){ if (now(q)) fail(true); });
    }
    var r0 = root(), eng = base;
    if (r0 && r0.hasAttribute('data-wd-paged')) {
      eng = F.paged(inp, load, base);
      var server = eng.server;
      eng.server = function(q){ var p = server(q); if (!p) fail(false); return p; };   /* 목록이 이미 그 글이다 — 앞 글의 실패 줄을 걷는다 */
      eng.zero = function(){ return document.querySelector('[data-wd-fzero]'); };      /* 0건 줄은 뿌리 안에도 뒤에도 선다 */
    }
    return {apply: eng.apply, server: eng.server, names: eng.names, top: eng.top, zero: eng.zero,
            url: function(q){ return q === q0 ? null : addr(q) + location.hash; }};
  }

  function unpin(api){ if (pin) { pin = ''; api.run(); } }
  function land(api){
    var r = root(), L = window.wdLand;
    if (!pin || landed || !r || !L) return;
    var same = Array.prototype.filter.call(r.querySelectorAll('[data-at]'), function(x){ return x.getAttribute('data-at') === pin; });
    /* 두 벌로 서는 행은 지금 폭에 그려진 쪽 — 접이 안이라 둘 다 안 그려졌으면 첫 행 */
    var row = same.filter(function(x){ return x.getClientRects && x.getClientRects().length; })[0] || same[0];
    if (!row) return;
    landed = true;
    for (var e = row.parentElement; e && e !== r; e = e.parentElement) if (e.tagName === 'DETAILS') e.open = true;
    L.mark(row);
    /* 나갔는지는 착지 모듈이 가른다(창을 떠난 것은 아니다) — 그 듣개가 먼저 돌아 표시를 뗐으면 나간 것이다 */
    row.addEventListener('focusout', function(){ if (!row.hasAttribute('data-wd-at')) unpin(api); });
  }

  /* 서버가 목록 조각에 실은 전체 수(`data-wd-total-n`, 맡길 거리) — 조각을 다시 받으면 칸의 분모도 그 수로 고친다 */
  function syncTotal(inp, r){
    var t = r && r.querySelector('[data-wd-total-n]'), n = t ? parseInt(t.getAttribute('data-wd-total-n'), 10) : NaN;
    if (!isNaN(n) && inp.getAttribute('data-wd-total-all') !== String(n)) inp.setAttribute('data-wd-total-all', String(n));
  }
  /* 새로 온 목록을 다시 재야 하나 — 칸에 글이 있거나, 칸은 비었는데 서버가 거른 목록이 왔다(옛 `q` 로 나간 갱신이 비운 뒤에 닿았다) */
  function owed(api, r){
    var m = r.querySelector('[data-wd-total]');
    return !!api.q() || !!(m && m.getAttribute('data-q'));
  }
  var WATCH = '[data-title], [data-wd-fgroup], [data-wd-total], [data-wd-total-n]';
  function moved(rec){
    function has(n){ return n.nodeType === 1 && (n.matches(WATCH) || !!n.querySelector(WATCH)); }
    return some(rec.addedNodes, has) || some(rec.removedNodes, has);
  }
  function watch(inp, api, r){
    if (inp._wdRowsRoot === r) return;
    inp._wdRowsRoot = r;
    syncTotal(inp, r);          /* 칸이 갈려 끼워지는 몸통 밖에 선 화면(관전)은 새 뿌리의 분모를 지금 읽는다 */
    if (!window.MutationObserver) return;
    new window.MutationObserver(function(recs){
      if (!some(recs, moved)) return;
      syncTotal(inp, r);
      if (owed(api, r)) api.run();
      var a = document.activeElement;
      if (!a || a === document.body) land(api);
    }).observe(r, {childList: true, subtree: true});
  }

  function attach(){
    var r = root();
    each(document.querySelectorAll('[data-wd-filter][data-wd-lst]'), function(inp){
      if (!r || inp.getAttribute('data-wd-lst') !== SEL) return;
      var old = inp._wdFilter, api = F.mount(inp, old ? null : engine(inp));
      if (!old) inp.addEventListener('focus', function(){ unpin(api); });
      else if (inp._wdRowsRoot !== r && owed(api, r)) api.run();
      watch(inp, api, r);
      land(api);
      if (!old && !landed && location.hash === '#find') inp.focus();
    });
  }
  attach();
  document.addEventListener('wd:regrown', attach);
})();
