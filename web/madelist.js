/* 이슈 화면 「만든 순」 보기(이슈 #2344 판 2, 판단 13·32·33·38, r1 점검 문항 3·13·14) — `made_view.render_page` 끝 인라인.
   몸통 뿌리는 `[data-pane=made]`(조각 주소 `data-mv-src`, 받은 시각 `data-at`). 자리는 data 속성으로 찾는다.
   - 상태 고르기 칸(`select[data-mv-state]`, 1180px 아래) — 고르면 그 칸 값(쪽 주소)으로 간다. 거르기 글은 지금 칸의 글로.
   - 「날짜로 가기」(`form[data-mv-date]`) — 칩을 누르면 기기 날짜 고르기를 열고, 고르면 지금 주소에 `from` 을 달아 간다.
   - 「다음 100건 보기」(`a[data-mv-more]`) — 조각 `…/rows?<지금 쿼리>&offset=n` 을 받아 행 끝에 덧붙인다(바꾸지 않는다 — 위치를
     잃지 않게). 덩이의 첫 날 머리가 앞 덩이의 마지막 날과 같으면 그 머리를 버린다(같은 날을 다시 세우지 않는다). 받는 동안 그
     줄이 「받는 중」, 실패하면 그 자리에 「못 받음」 줄과 「다시 받기」.
   - 받은 뿌리의 `<template data-mv-order>` 는 ⋯ 메뉴의 차례 바꾸기 항목이다(이슈 #20525 판 2) — ⋯ 는 뿌리 밖이라 갈리지 않는데, 「내 요청」 칩을
     켜고 끄면 고를 차례가 바뀐다. 갈아 낀 뒤 ⋯ 의 그 항목(`[data-keepq]`)과 도움말 글만 바꾼다.
   - `window._mvMore()` — 가벼운 판(made.js)이 받은 끝을 넘을 때 부르는 「다음 100건」. 덧붙였으면 true 로 풀리는 약속.
   - `window._mvRefresh()` — 거르기 칸(`issuefind.js`)이 치는 대로 부르는 서버 맞춤. `offset` 없는 조각(몸통 뿌리째)을 받아 갈아
     낀다(갈아 낀 뒤 `mv:rows` 사건 — 가벼운 판이 고른 행을 다시 찾는다). 늦게 온 옛 응답은 버린다. 실패하면 옛 목록을 그대로 두고 머리 줄 아래 「못 받음」 줄(받은 시각 + 「다시 받기」).
   - `window._mvAgain()` — 행 하나를 바꾼 뒤(web/rowacts.js)의 다시 받기. 「다음 100건」으로 편 끝까지(`upto`) 한 번에 받아 갈아 껴 목록이 줄지 않고
     스크롤이 그대로다. 받는 사이에 100건을 더 폈으면 그 끝까지 다시 받는다. 초점은 부른 쪽이 돌린다.
   주소는 지금 쪽 주소(`location`)와 뿌리의 `data-mv-src` 에서 만든다 — 경로 접두가 있는 배포 사본에서도 맞다. */
(function(){
  if (window._mvl) return;
  window._mvl = 1;
  var seq = 0;
  function pane(){ return document.querySelector('[data-pane=made]'); }
  function filt(){ var i = document.querySelector('[data-wd-filter]'); return i ? i.value.trim() : ''; }
  function enc(v){
    return encodeURIComponent(v).replace(/[!'()*~]/g, function(c){ return '%' + c.charCodeAt(0).toString(16).toUpperCase(); });
  }
  /* 주소의 쿼리 한 칸을 바꾼다(빈 값이면 뺀다) — 다른 칸은 그대로 */
  function setParam(href, k, v){
    var h = href.indexOf('#');
    if (h >= 0) href = href.slice(0, h);
    var i = href.indexOf('?'), path = i < 0 ? href : href.slice(0, i), qs = i < 0 ? '' : href.slice(i + 1);
    var ps = qs.split('&').filter(function(p){ return p && p.split('=')[0] !== k; });
    if (v) ps.push(k + '=' + enc(v));
    return path + (ps.length ? '?' + ps.join('&') : '');
  }
  function here(){ return location.pathname + location.search; }
  /* 조각 주소 — 뿌리 `data-mv-src` + 지금 쿼리(고른 행·덧붙임 자리는 뺀다) */
  function rowsUrl(offset, q){
    var p = pane(), u = setParam(setParam(here(), 'sel', ''), 'offset', offset ? String(offset) : '');
    if (typeof q === 'string') u = setParam(u, 'q', q);
    var i = u.indexOf('?');
    return (p ? p.getAttribute('data-mv-src') : '') + (i < 0 ? '' : u.slice(i));
  }
  function ic(n){ return '<span class="msr" aria-hidden="true">' + n + '</span>'; }
  function esc(s){ return String(s).replace(/[&<>"]/g, function(c){ return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]; }); }
  function get(url){
    return fetch(url, {credentials: 'same-origin'}).then(function(res){
      if (!res.ok) throw new Error(res.status);
      return res.text();
    });
  }
  function nodeOf(h){
    var t = document.createElement('template');
    t.innerHTML = h;
    return t.content.firstElementChild;
  }
  /* 「못 받음」 줄(판단 33) — 옛 목록을 그대로 두고 그 위(또는 다음 100건 자리)에 선다 */
  function failLine(retry){
    var p = pane(), at = p ? p.getAttribute('data-at') : '';
    var d = document.createElement('div');
    d.className = 'mv-state mv-fail';
    d.setAttribute('data-mv-fail', '');
    d.setAttribute('role', 'alert');
    d.innerHTML = '<span class="mv-dng">' + ic('warning') + '</span><span class="mv-grow">목록을 받지 못했다. '
      + esc(at) + ' 에 받은 목록을 그대로 둔다</span>'
      + '<button type="button" class="btn sm ghost" data-mv-retry data-keep-label="next">' + ic('refresh') + '다시 받기</button>';
    d.querySelector('[data-mv-retry]').addEventListener('click', function(){ d.remove(); retry(); });
    return d;
  }
  function clearFail(root){ Array.prototype.forEach.call((root || document).querySelectorAll('[data-mv-fail]'), function(x){ x.remove(); }); }
  function busy(on){
    var p = pane();
    if (!p) return;
    var b = p.querySelector('[data-mv-busy]');
    if (on && !b) {
      b = document.createElement('p');
      b.className = 'mv-state';
      b.setAttribute('data-mv-busy', '');
      b.setAttribute('role', 'status');
      b.innerHTML = '<span class="mv-mut">' + ic('hourglass_top') + '</span><span class="mv-grow">받는 중</span>';
      var head = p.querySelector('.mv-head');
      if (head) head.after(b); else p.prepend(b);
    } else if (!on && b) b.remove();
  }

  /* ⋯ 메뉴의 차례 바꾸기 항목을 새 뿌리의 것으로 — 폰의 「더 보기」도 같은 메뉴를 연다 */
  function orderItems(node){
    var t = node.querySelector('template[data-mv-order]'), s = document.querySelector('summary[data-pact=viewmore]');
    var old = s ? s.parentNode.querySelectorAll('a[data-keepq]') : [];
    if (!t || !old.length) return;
    var name = function(x){ return x.textContent; }, map = Array.prototype.map;
    var was = map.call(old, name).join(' · '), now = map.call(t.content.children, name).join(' · ');
    old[0].before(document.importNode(t.content, true));
    Array.prototype.forEach.call(old, function(x){ x.remove(); });
    ['title', 'data-tip'].forEach(function(k){ if (s.hasAttribute(k)) s.setAttribute(k, s.getAttribute(k).replace(was, now)); });
  }

  /* 거르기 칸의 서버 맞춤 — 몸통 뿌리째 갈아 낀다. q: 주소의 글 대신 실을 글(칸에 번호 주소 꼴이 있으면 빈 글) */
  function refresh(q){
    return swap(rowsUrl(0, q), refresh);
  }
  /* 지금 편 목록이 끝나는 자리 — 「다음 100건」이 남았으면 그 줄의 값, 다 폈으면 첫 자리 + 행 수 */
  function from(){ return parseInt(new URLSearchParams(location.search).get('offset'), 10) || 0; }
  function end(){
    var p = pane(), a = p && p.querySelector('a[data-mv-more]');
    return a ? parseInt(a.getAttribute('data-mv-more'), 10) || 0 : from() + (p ? p.querySelectorAll('[data-mv-rows] a.mv-row').length : 0);
  }
  function again(){
    var to = end();
    return swap(setParam(rowsUrl(from()), 'upto', String(to)), again, function(){ return end() > to; });
  }
  /* url 의 몸통 뿌리로 갈아 낀다. retry: 못 받았을 때 「다시 받기」. grew: 받는 사이에 목록이 더 펴졌나 — 그러면 버리고 다시 받는다 */
  function swap(url, retry, grew){
    var n = ++seq, old = pane();
    if (!old) return Promise.resolve();
    clearFail(old);
    var t = grew ? 0 : setTimeout(function(){ if (n === seq) busy(true); }, 300);   /* 금방 오면 「받는 중」을 안 띄운다. 행 동작 뒤에는 늘 안 띄운다 — 머리에 줄이 서면 보던 자리가 밀리고, 알림이 이미 말했다 */
    return get(url).then(function(h){
      if (n !== seq) return;
      if (grew && grew()) return retry();
      var node = nodeOf(h), cur = pane();
      if (!node || !cur || !node.matches('[data-pane=made]')) throw new Error('shape');
      if (window._wfindKeep && !window._wfindKeep(cur, node)) return;      /* 글을 지운 뒤에 온 앞 글의 목록이다(이슈 #20685) */
      if (cur.getAttribute('data-sel')) node.setAttribute('data-sel', cur.getAttribute('data-sel'));
      cur.replaceWith(node);
      orderItems(node);
      if (grew && window._wfindApply) window._wfindApply();       /* 화면 거르기가 서 있으면 새 행에도 건다 */
      document.dispatchEvent(new CustomEvent('mv:rows'));      /* 가벼운 판(made.js)이 고른 행 표시를 새 행에 다시 단다 */
    }).catch(function(){
      if (n !== seq) return;
      busy(false);
      var cur = pane(), head = cur && cur.querySelector('.mv-head');
      if (head) head.after(failLine(retry));
    }).then(function(){ clearTimeout(t); if (n === seq) busy(false); });
  }
  window._mvRefresh = refresh;
  window._mvAgain = again;
  window._mvParam = setParam;            /* 가벼운 판(made.js)이 주소의 `sel` 만 고친다 — 같은 인코딩(`%20`)으로 */

  /* 다음 100건 — 덧붙인다. 받기 약속(덧붙였으면 true, 못 받았으면 false)을 돌려준다 — 받는 중에 다시 부르면 같은 약속 */
  var inflight = null;
  function more(a){
    var p = pane(), list = p && p.querySelector('[data-mv-rows]');
    if (!list) return Promise.resolve(false);
    if (a.getAttribute('aria-busy') === 'true') return inflight || Promise.resolve(false);
    var off = parseInt(a.getAttribute('data-mv-more'), 10) || 0, label = a.querySelector('span:last-child'), was = label ? label.textContent : '';
    a.setAttribute('aria-busy', 'true');
    if (label) label.textContent = '받는 중';
    clearFail(p);
    return (inflight = get(rowsUrl(off)).then(function(h){
      var node = nodeOf(h);
      if (!node || !node.hasAttribute('data-mv-chunk')) throw new Error('shape');
      var days = list.querySelectorAll('[data-mv-day]'), last = days.length ? days[days.length - 1].getAttribute('data-mv-day') : '';
      var first = node.querySelector('[data-mv-day]');
      if (first && first === node.firstElementChild && first.getAttribute('data-mv-day') === last) first.remove();
      var nxt = node.querySelector('[data-mv-more]');
      if (nxt) nxt.remove();
      while (node.firstChild) list.appendChild(node.firstChild);
      if (nxt) a.replaceWith(nxt); else a.remove();
      /* 화면 거르기가 서 있으면 새 행에도 건다(issuefind.js) */
      if (window._wfindApply) window._wfindApply();
      return true;
    }).catch(function(){
      a.removeAttribute('aria-busy');
      if (label) label.textContent = was;
      a.before(failLine(function(){ more(a); }));
      return false;
    }).then(function(ok){ inflight = null; return ok; }));
  }
  /* 가벼운 판(made.js)의 이전·다음·j/k 가 받은 끝을 넘을 때 — 남은 것이 없으면 false(문항 14) */
  window._mvMore = function(){
    var p = pane(), a = p && p.querySelector('a[data-mv-more]');
    return a ? more(a) : Promise.resolve(false);
  };

  document.addEventListener('click', function(e){
    var t = e.target && e.target.closest ? e.target : null;
    if (!t) return;
    var a = t.closest('a[data-mv-more]');
    if (a && !e.button && !e.ctrlKey && !e.metaKey && !e.shiftKey) { e.preventDefault(); more(a); return; }
    var lab = t.closest('form[data-mv-date] label');
    if (lab) {
      var inp = lab.querySelector('input[type=date]');
      if (inp && inp.showPicker) {
        e.preventDefault();
        try { inp.showPicker(); } catch (_) { inp.focus(); }
      }
    }
  });
  document.addEventListener('change', function(e){
    var t = e.target;
    if (!t || !t.matches) return;
    if (t.matches('select[data-mv-state]')) {
      location.href = setParam(t.value, 'q', filt());
    } else if (t.matches('form[data-mv-date] input[type=date]') && t.value) {
      location.href = setParam(setParam(setParam(here(), 'offset', ''), 'sel', ''), 'from', t.value);
    }
  });
  document.addEventListener('submit', function(e){
    var f = e.target;
    if (!f || !f.matches || !f.matches('form[data-mv-date]')) return;
    var inp = f.querySelector('input[type=date]');
    e.preventDefault();
    if (inp && inp.value) location.href = setParam(setParam(setParam(here(), 'offset', ''), 'sel', ''), 'from', inp.value);
  });
})();
