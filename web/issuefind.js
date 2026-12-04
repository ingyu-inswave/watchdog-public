/* 이슈 화면 거르기 칸(이슈 #2344 판단 4·5·31·33·41, r1 점검 문항 15·17) — 차례별·만든 순·상태별이 같이 쓴다.
   칸(`[data-wd-filter]`)은 `flow_view.toolbar` 가 그린다. 규칙은 번호 앞자리·제목 낱말 모두(대소문자 무시)이고 본문은 안 본다.
   - 치는 순간 화면의 행을 곧바로 거른다(`localFilter`) — 서버 조각은 2~4초 걸려 그것만 기다리면 「치는 대로」가 아니다.
     행의 `data-ids`(번호, 차례별은 사슬 구성원까지)·`data-title` 을 서버 규칙(`tracker.filter_match`)대로 보고, 안 맞는 행·빈
     묶음을 숨기고 묶음 개수를 고치고 정지 행·0건 줄(`data-nomatch`)·길잡이 줄(`data-guides`)을 켜고 끈다. 그렇게
     거른 목록은 뿌리에 `data-lq` 를 단다. 차례별 길잡이의 「끝난 이슈까지 만든 순에서 보기 — n건」(판단 7·41)은 n 을 서버만
     센다 — 글이 바뀌면 n 자리(`data-mn`, 그 수의 글 `data-mq`)를 숨겼다가 서버 맞춤이 새 n 으로 채운다. 차례별 대기는 앞
     `issues.WAIT_FOLD_AFTER` 건 뒤를 숨긴 채(`data-wover`) 싣고 「대기 n건 모두」 줄(`data-wmore`, 판단 40)로 넘긴다 — 거를 때만
     그 뒤 행에서 맞는 것을 켜고 줄은 숨긴다.
   - 그 뒤 150ms 쉬면 서버 결과로 맞춘다 — 차례별은 flow.js 의 조각 갱신(`window._wfRefresh`, 30초 갱신과 같은 길
     `/issues/flow?q=`)을, 만든 순은 madelist.js 의 몸통 맞춤(`window._mvRefresh` — `/issues/made/rows?<지금 쿼리>`, 뿌리
     `[data-pane=made]`)을, 상태별은 목록 몸통 조각(`…&frag=rows`, 뿌리 `[data-pane=ilist]`)을 받아 갈아 낀다(화면에 없던 행도
     온다). 서버가 거른 목록은 뿌리에 `data-q` 가 선다. 칸은 갈지 않으니 포커스가 남는다. 만든 순의 화면 거르기는 행이 빈 만든 날
     머리(`data-mv-day`)와 표(`data-mv-tbl`)도 숨긴다.
   - 차례별에서 화면 거르기가 고른 행을 숨기면 flow.js 의 `window._wfFollow` 가 고름·상세 칸을 걸린 첫 행으로 옮긴다
     (0건이면 상세 칸에 안내 한 줄, 이슈 #2368) — 서버 조각을 기다리는 동안 상세 칸이 목록에 없는 이슈에 남지 않는다.
   - 글은 주소(`q`, `history.replaceState` — 뒤로 가기 기록을 늘리지 않는다)와 나눔 단추 주소(`data-base` + `q`)에 싣는다 —
     보기를 바꾸거나 뒤로 와도 글이 남는다. `data-keepq` 를 단 링크(`href`)·고르기 칸 값(`option`)·숨은 칸(`input`)은 다른 쿼리를
     그대로 두고 `q` 만 고친다(만든 순 칩·⋯ 차례 뒤집기·날짜로 가기 폼).
   - 번호 주소 꼴(`#12`·`1.2`·`r 3` …, 칸의 `data-jump`)은 주소에 싣지도 몸통을 받지도 않는다 — `/issues?q=%2312` 는 서버가
     그 대상으로 302 하므로 실으면 새로 고침·뒤로 가기가 상세에 떨어진다. Enter 만 그 글을 서버의 번호 바로 가기에 맡긴다.
   - Enter: 그 밖의 글은 화면에서 그 글로 거른 행(`data-lq`/`data-q` 가 그 글)의 맨 위 보이는 행 상세로 곧바로 간다. 화면에
     맞는 행이 없으면 서버 결과를 받아(화면 밖 행이 있을 수 있다) 고르고, 그래도 없으면 관제소 검색 창을 그 글로 연다. 서버
     결과가 그 글로 걸러진 목록이 아니면(건너뜀·실패) 옛 목록에서 고르지 않고 그 글을 실은 쪽으로 간다.
   - 「본문까지 찾기」 줄(`a[data-sw-q]`)은 그 자리에서 검색 창(`window._sw`)을 연다. 창이 없으면 링크대로 검색 쪽으로 간다.
   - 상태별에서 받은 몸통이 끌기 목록(뿌리 `data-drag` — 거르기가 풀린 기본 목록)이면 갈아 끼우지 않고 쪽을 새로 연다 —
     끌기 스크립트(reorder.js)는 처음 연 목록에만 붙는다. 새 쪽에서 칸에 포커스를 되돌린다.
   자리는 data 속성(data-wd-filter, data-base, data-keepq, data-clear, data-pane, data-sw-q)으로 찾는다 — 클래스 이름에 기대지 않는다.
   주소는 모두 지금 쪽 주소(`location.pathname`)에서 만든다 — 경로 접두가 있는 배포 사본에서도 그대로 맞다. */
(function(){
  if (window._wfind) return;
  window._wfind = 1;
  var inp = document.querySelector('[data-wd-filter]');
  if (!inp) return;
  var view = inp.getAttribute('data-view');
  var JUMP = null;
  try { JUMP = new RegExp(inp.getAttribute('data-jump') || '(?!)', 'i'); } catch (_) { JUMP = /(?!)/; }
  var clr = inp.parentElement ? inp.parentElement.querySelector('[data-clear]') : null;
  var DEBOUNCE = 150, timer = null, seq = 0, FOCUS_KEY = 'wd.wfind';

  function val(){ return inp.value.trim(); }
  /* `!'()*~` 까지 %XX 로 — 돌아올 자리(`back`)를 거르는 서버 문자집합이 그 글자를 받지 않는다(`issues.safe_back`) */
  function enc(q){
    return encodeURIComponent(q).replace(/[!'()*~]/g, function(c){ return '%' + c.charCodeAt(0).toString(16).toUpperCase(); });
  }
  /* 주소(쿼리·해시 포함)의 q 만 바꾼다 — 다른 거르기(state·tag …)는 그대로 둔다 */
  function withQ(href, q){
    var h = href.indexOf('#'), hash = h < 0 ? '' : href.slice(h);
    if (h >= 0) href = href.slice(0, h);
    var i = href.indexOf('?'), path = i < 0 ? href : href.slice(0, i), qs = i < 0 ? '' : href.slice(i + 1);
    var ps = qs.split('&').filter(function(p){ return p && p.split('=')[0] !== 'q' && p.split('=')[0] !== 'frag'; });
    if (q) ps.push('q=' + enc(q));
    return path + (ps.length ? '?' + ps.join('&') : '') + hash;
  }
  function here(q){ return withQ(location.pathname + location.search, q); }
  function sync(){
    var q = val();
    try { history.replaceState(history.state, '', here(q) + location.hash); } catch (_) {}
    Array.prototype.forEach.call(document.querySelectorAll('[data-tabs] a[data-base]'), function(a){
      a.setAttribute('href', withQ(a.getAttribute('data-base'), q));
    });
    Array.prototype.forEach.call(document.querySelectorAll('[data-keepq]'), function(x){
      if (x.tagName === 'A') x.setAttribute('href', withQ(x.getAttribute('href'), q));
      else if (x.tagName === 'OPTION') x.value = withQ(x.value, q);
      else if (x.tagName === 'INPUT') x.value = q;
    });
    /* 몸통 밖 빠른 등록 폼의 돌아올 자리도 지금 글로(목록 안 폼은 몸통 조각이 함께 갈린다) */
    Array.prototype.forEach.call(document.querySelectorAll('form input[name=back]'), function(b){
      if (!b.closest('[data-pane]') && /^\/issues\?/.test(b.value || '')) b.value = withQ(b.value, q);
    });
    if (clr) clr.hidden = !inp.value;
  }
  function root(){ return document.querySelector('[data-pane=list],[data-pane=ilist],[data-pane=made]'); }
  /* 서버 `tracker.filter_match` 와 같은 규칙 — 낱말 모두가 제목에 들거나, 번호꼴 낱말은 번호 앞자리로도 맞는다 */
  function match(q, ids, title){
    var t = (title || '').toLowerCase(), ws = q.split(/\s+/);
    for (var i = 0; i < ws.length; i++) {
      var w = ws[i], m = /^#?(\d+)$/.exec(w), ok = !w;
      for (var j = 0; m && !ok && j < ids.length; j++) ok = ids[j].indexOf(m[1]) === 0;
      if (!ok && t.indexOf(w.toLowerCase()) < 0) return false;
    }
    return true;
  }
  function each(list, f){ Array.prototype.forEach.call(list || [], f); }
  /* 화면 거르기(머리말) — 서버 조각이 오면 그것이 정본으로 갈린다 */
  function localFilter(q){
    var r = root();
    if (!r) return 0;
    var hit = 0;
    each(r.querySelectorAll('[data-title]'), function(x){
      var ok = !q || match(q, (x.getAttribute('data-ids') || '').split(' ').filter(Boolean), x.getAttribute('data-title'));
      /* 대기 「모두」 줄 뒤 행(`data-wover`)은 거를 때 맞는 것만 선다 — 안 거르면 숨은 채다 */
      x.hidden = !ok || (!q && x.getAttribute('data-wover') !== null);
      if (!ok) return;
      hit++;
      /* 차례별 접이(내 차례 「오래 끊긴 회차」) 안의 맞는 행은 접이를 편다 */
      var d = q && view === 'turn' && x.closest ? x.closest('details') : null;
      if (d && r.contains(d)) d.open = true;
    });
    each(r.querySelectorAll('[data-key^="halt-"]'), function(x){ x.hidden = !!q; });    /* 정지 행은 이슈가 아니다 */
    /* 차례별 접이 — 안에 보이는 행이 없으면 손잡이째 숨긴다 */
    if (view === 'turn') each(r.querySelectorAll('details'), function(d){
      var rs = d.querySelectorAll('[data-title]'), on = false;
      each(rs, function(x){ if (!x.hidden) on = true; });
      if (rs.length) d.hidden = !!q && !on;
    });
    /* 묶음(차례별 뿌리 바로 아래 section) — 보이는 행이 없으면 숨기고, 개수 알약은 보이는 행 수(비우면 처음 값) */
    each(r.children, function(sec){
      if (sec.tagName !== 'SECTION') return;
      var n = 0;
      each(sec.querySelectorAll('[data-title], [data-key^="halt-"]'), function(x){ if (!x.hidden) n++; });
      sec.hidden = !!q && !n;
      var pill = sec.querySelector('h2 .pill');
      if (!pill) return;
      if (!pill.hasAttribute('data-n0')) pill.setAttribute('data-n0', pill.textContent);
      pill.textContent = q ? String(n) : pill.getAttribute('data-n0');
    });
    /* 만든 순 — 보이는 행이 없는 만든 날 머리는 숨기고(머리 다음 행들이 그날 행이다), 다 숨으면 표(열 머리째)를 숨긴다 */
    if (view === 'made') {
      var day = null, seen = false;
      each(r.querySelectorAll('[data-mv-rows] > *'), function(x){
        if (x.hasAttribute('data-mv-day')) { if (day) day.hidden = !!q && !seen; day = x; seen = false; }
        else if (!x.hidden) seen = true;
      });
      if (day) day.hidden = !!q && !seen;
      var tbl = r.querySelector('[data-mv-tbl]');
      if (tbl) tbl.hidden = !!q && !hit;
    }
    var none = r.querySelector('[data-nomatch]'), g = r.querySelector('[data-guides]'), a = r.querySelector('[data-sw-q]');
    if (none) { none.hidden = !(q && !hit); none.textContent = '「' + q + '」 에 맞는 이슈가 없다'; }
    if (g) g.hidden = !q;
    /* 차례별 「끝난 이슈까지 만든 순에서 보기」 줄의 수(`data-mn`)는 그 글(`data-mq`)의 수일 때만 — 글이 바뀌면 서버 맞춤이 새
       수를 채울 때까지 숨긴다(링크 주소는 `data-keepq` 라 sync 가 고친다). 대기 「모두」 줄은 거르는 동안 숨는다 */
    var mn = r.querySelector('[data-mn]');
    if (mn) mn.hidden = mn.getAttribute('data-mq') !== q;
    each(r.querySelectorAll('[data-wmore]'), function(x){ x.hidden = !!q; });
    if (a && q) {
      a.setAttribute('data-sw-q', q);
      a.setAttribute('href', (a.getAttribute('data-search') || '') + enc(q));
      var sp = a.querySelector('[data-gt]');               /* 글 자리 — 맨 span 은 앞의 아이콘(글꼴 리거처)이다 */
      if (sp) sp.textContent = '본문까지 찾기 — 검색 창에서 「' + q + '」';
    }
    if (q) r.setAttribute('data-lq', q); else r.removeAttribute('data-lq');
    return hit;
  }
  /* 지금 목록이 그 글로 걸러졌나 — 서버(`data-q`)든 화면(`data-lq`)이든 */
  function filteredFor(r, q){ return !!r && ((r.getAttribute('data-q') || '') === q || (r.getAttribute('data-lq') || '') === q); }
  /* 상태별 — 목록 몸통 조각을 받아 갈아 낀다. 늦게 온 옛 응답은 버린다 */
  function swapList(){
    var n = ++seq, url = here(val());
    url += (url.indexOf('?') < 0 ? '?' : '&') + 'frag=rows';
    return fetch(url, {credentials: 'same-origin'}).then(function(res){
      if (!res.ok) throw new Error(res.status);
      return res.text();
    }).then(function(h){
      if (n !== seq) return;
      var t = document.createElement('template');
      t.innerHTML = h;
      var node = t.content.firstElementChild, old = document.querySelector('[data-pane=ilist]');
      if (!node || !old || !node.matches('[data-pane=ilist]')) return;
      if (node.hasAttribute('data-drag')) { reopen(); return; }
      old.replaceWith(node);
    }).catch(function(){});
  }
  function reopen(){
    try { sessionStorage.setItem(FOCUS_KEY, '1'); } catch (_) {}
    location.replace(here(val()) + location.hash);
  }
  function run(){
    clearTimeout(timer);
    timer = null;
    if (JUMP.test(val())) return Promise.resolve();      /* 번호 주소 꼴 — Enter 만 서버에 맡긴다(머리말) */
    sync();
    if (view === 'list') return swapList();
    if (view === 'made') return window._mvRefresh ? window._mvRefresh() : Promise.resolve();
    return window._wfRefresh ? window._wfRefresh() : Promise.resolve();
  }
  /* 덧붙인 행에도 지금 글로 화면 거르기를 건다(madelist.js 「다음 100건」) */
  window._wfindApply = function(){ if (val() && !JUMP.test(val())) localFilter(val()); };
  inp.addEventListener('input', function(){
    if (clr) clr.hidden = !inp.value;
    if (!JUMP.test(val())) {                              /* 곧바로 — 번호 주소 꼴은 목록을 그대로 둔다 */
      localFilter(val());
      if (window._wfFollow) window._wfFollow();           /* 고른 행을 숨겼으면 상세 칸이 따라온다(flow.js, 이슈 #2368) */
    }
    clearTimeout(timer);
    timer = setTimeout(run, DEBOUNCE);
  });

  function openSearch(q){
    if (window._sw && window._sw.open) { window._sw.open(null, {q: q}); return; }
    var a = document.querySelector('a[data-sw-q]');
    if (a) location.href = a.getAttribute('href');
  }
  /* 맨 위 행의 이슈 상세 — 번호를 그대로 친 이슈가 목록에 있으면 그 행(판단 39), 아니면 보이는 행이 먼저, 없으면 접힌
     자리(접힌 「오래 끊긴 회차」 등)의 첫 행. 행은 차례별 `[data-nav-item]`·상태별 `.row` 이고 열쇠(`data-key`)가 있는 것만 — 상태별의
     번호 후보 카드(`#jump`)는 행이 아니다 */
  function topIssue(q){
    var r = root(), rows = r ? r.querySelectorAll('[data-nav-item][data-key], .row[data-key]') : [], hid = null;
    var m = /^#?(\d+)$/.exec(q), exact = m && r ? r.querySelector('[data-key="issue-' + m[1] + '"]') : null;
    if (exact && !exact.hidden) rows = [exact];
    for (var i = 0; i < rows.length; i++) {
      if (rows[i].hidden) continue;                        /* 화면 거르기가 숨긴(안 맞는) 행 */
      /* 만든 순 행은 행 자체가 상세 링크다(`a.mv-row`) */
      var links = rows[i].matches('a[href]') ? [rows[i]] : rows[i].querySelectorAll('a[href]'), a = null;
      for (var j = 0; j < links.length && !a; j++) if (/\/issues\/\d+(?:[?#]|$)/.test(links[j].getAttribute('href'))) a = links[j];
      if (!a) continue;
      if (rows[i].offsetParent !== null) return a.getAttribute('href');
      if (!hid) hid = a.getAttribute('href');
    }
    return hid;
  }
  function pick(q){
    var r = root();
    if (!r || (r.getAttribute('data-q') || '') !== q) { location.href = here(q); return; }   /* 그 글로 걸러진 목록이 아니다 */
    var href = topIssue(q);
    if (href) location.href = href;
    else openSearch(q);
  }
  inp.addEventListener('keydown', function(e){
    if (e.key !== 'Enter' || e.isComposing || e.ctrlKey || e.metaKey || e.altKey) return;
    e.preventDefault();
    var q = val();
    if (!q) return;
    if (JUMP.test(q)) { location.href = here(q); return; }    /* 서버가 번호 주소로 302 한다(jump) */
    /* 화면에서 그 글로 거른 맨 위 행이 있으면 곧바로 간다(서버 결과를 기다리지 않는다) */
    var r = root();
    if (!filteredFor(r, q)) localFilter(q);
    var href = filteredFor(root(), q) ? topIssue(q) : null;
    if (href) { location.href = href; return; }
    /* 화면에 맞는 행이 없다 — 서버만 아는 행이 있을 수 있어 받은 뒤 고른다. 이미 서버가 그 글로 거른 목록이고 받기가 기다리지
       않으면 그대로 고른다. 디바운스 타이머는 run 이 지운다(살아 남으면 두 번째 받기가 나가 첫 응답이 버려진다) */
    if (timer === null && (root().getAttribute('data-q') || '') === q) pick(q);
    else Promise.resolve(run()).then(function(){ pick(q); });
  });
  if (clr) clr.addEventListener('click', function(){
    inp.value = '';
    run();
    inp.focus();
  });
  document.addEventListener('click', function(e){
    var a = e.target && e.target.closest ? e.target.closest('a[data-sw-q]') : null;
    if (!a || !window._sw || e.button || e.ctrlKey || e.metaKey || e.shiftKey) return;
    e.preventDefault();
    window._sw.open(null, {q: a.getAttribute('data-sw-q')});
  });
  try {
    if (sessionStorage.getItem(FOCUS_KEY)) {
      sessionStorage.removeItem(FOCUS_KEY);
      inp.focus();
      var n = inp.value.length;
      inp.setSelectionRange(n, n);
    }
  } catch (_) {}
})();
