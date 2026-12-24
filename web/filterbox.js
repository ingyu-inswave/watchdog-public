/* 목록 거르기 칸 공용 모듈(이슈 #20007 판 3, 시안 판단 25~31·39·44·45) — `window.wdFilter` 하나.
   칸 HTML 은 `ui.filter_box`, 0건 줄은 `ui.filter_zero` 가 그린다. 화면 엔진은 「무엇을 거르나」만 넘기고(`mount(input, eng)`),
   칸 일은 여기서 한 벌로 한다 — 어느 목록이든 같은 손맛이다.
   - 치는 순간 `eng.apply(q)` → 칸 안 수(`<output>` 「{센 것} n건」, 글이 있을 때만, 서버가 아직 안 셌으면 「n건+」. 칸에
     `data-wd-total-all` 이 있으면 「{센 것} n/전체건」이고, 돌려받은 것에 `on: true`(칩 필터가 켜짐, #20485 판단 91)가 있으면 글이 없어도 선다) · 지우기 단추 ·
     `<kbd>` 힌트(글이 있으면 숨는다) · 0건 줄(칩 줄은 안 숨긴다. 돌려받은 것에 `beside`(센 수 밖에 보이는 행 수)가 있으면 0건이어도
     안 켠다 — 이슈 화면의 두 탭 층, 이슈 #20145 판 3) · `[data-wd-fhide]` 접기(거르는 동안 목록 밖 절) ·
     칠하기(CSS Custom Highlight `wd-filter`, API 가 없으면 안 칠한다).
   - 그 뒤 150ms 쉬면 `data-wd-nourl` 이 아닌 칸은 주소 `q`(`history.replaceState` — 뒤로 가기 기록을 늘리지 않는다)와
     `[data-keepq]` 링크(`href`)·고르기 칸 값(`option`)·숨은 칸(`input`)의 `q` 를 고치고, `eng.server(q)` 가 있으면 서버 맞춤을 부른
     뒤 `eng.apply` 를 다시 불러 수를 고친다(늦게 온 옛 응답은 버린다). `eng.url(q)` 가 `false` 면 그 글은 주소에 싣지 않는다
     (이슈 화면의 번호 주소 꼴 — 실으면 새로 고침이 서버 302 로 상세에 떨어진다). 글자를 돌려주면 그 주소를 통째로(해시까지)
     싣고 `[data-keepq]` 는 그대로 고친다(세션 화면 — `q` 만 실으면 옛 주소로 읽혀 302 된다). 화면 엔진이 서버 결과를 기다려야 하면
     (Enter 가 화면 밖 행을 고를 때) `mount` 가 돌려준 `flush()` 로 쉬는 시간을 건너뛴다 — 주소와 서버 맞춤을 곧바로 하고 그
     약속을 돌려준다(남은 쉬는 시간 타이머는 지운다 — 같은 글을 두 번 받지 않는다).
   - Enter(한글 조합 중 제외): 늘 기본 동작을 막는다 — 폼 안 칸이어도 폼을 보내지 않는다. `eng.top(q)` 가 주소면 그리로,
     `false` 면 아무것도 안 하고, 없으면(null) 관제소 검색 창을 그 글로 연다. `top` 은 Promise 를 돌려도 된다.
   - Esc(조합 중 제외): 글이 있으면 지우고, 빈 칸이면 칸에서 나간다(`blur` — 화면 위치는 그대로). 둘 다 기본 동작을 막아
     문서 단위 키 바탕(kbdbase.js)이 비킨다 — 칸 자리의 듣개라 그쪽보다 먼저 돈다.
   - 0건 줄의 「통합 검색에서 「q」 찾기」(`a[data-sw-q]`)는 그 자리에서 검색 창(`window._sw`)을 연다. 창이 없으면 링크대로 간다.
   - 칠할 낱말은 칸 글의 낱말이고, 엔진의 `words(q)` 가 있으면 그것을 더 칠한다(이슈 목록의 느슨한 맞춤, #20645).
   - 엔진 둘을 밖에 낸다. `basic(inp)` 는 실린 행만 거르는 기본 엔진, `paged(inp, load)` 는 나눠 싣는 목록(알림·세션, 이슈 #20007
     판 4)의 엔진이다 — 화면 행을 곧바로 거르고, 서버가 거른 조각의 표지(`<i hidden data-wd-total data-q>`)가 지금 글이면 그
     수를, 아니면 「n건+」를 낸다. 화면 엔진은 돌려받은 것에 제 일을 덧씌워 `mount` 에 넘긴다(web/listfind.js).
   - 이슈 목록은 `match` 에 행의 `data-first`(그 행이 든 일의 처음 이슈 번호)를 넘겨 칸 글이 그 번호와 같으면 그 일의 행을 모두 맞추고, 칸 아래
     일 상태 한 줄은 `workLine(root, q, 보이는 행)` 이 채운다(이슈 #20134 판단 46·56, web/issuefind.js).
   자리는 data 속성(data-wd-fbox·data-wd-filter·data-wd-fcount·data-wd-fclear·data-wd-fzero·data-wd-fhide·data-keepq)으로 찾는다 —
   클래스 이름에 기대지 않는다. 주소는 지금 쪽 주소(`location.pathname`)와 0건 줄 링크(`data-search`)에서 만든다 — 콘솔 경로
   글자가 없어 경로 접두가 있는 배포 사본에서도 그대로 맞다. 화면 인라인으로 싣고 두 번 실려도 한 벌이다. */
(function(){
  if (window.wdFilter) return;
  var DEBOUNCE = 150, HL = 'wd-filter', paints = [];

  function each(list, f){ Array.prototype.forEach.call(list || [], f); }
  /* `!'()*~` 까지 %XX 로 — 돌아올 자리(`back`)를 거르는 서버 문자집합이 그 글자를 받지 않는다(`issues.safe_back`) */
  function enc(q){
    return encodeURIComponent(q).replace(/[!'()*~]/g, function(c){ return '%' + c.charCodeAt(0).toString(16).toUpperCase(); });
  }
  /* 주소(쿼리·해시 포함)의 q 만 바꾼다 — 다른 거르기(state·tag …)는 그대로 두고, 조각 표지(frag)는 뗀다 */
  function withQ(href, q){
    href = href || '';
    var h = href.indexOf('#'), hash = h < 0 ? '' : href.slice(h);
    if (h >= 0) href = href.slice(0, h);
    var i = href.indexOf('?'), path = i < 0 ? href : href.slice(0, i), qs = i < 0 ? '' : href.slice(i + 1);
    var ps = qs.split('&').filter(function(p){ var k = p.split('=')[0]; return p && k !== 'q' && k !== 'frag'; });
    if (q) ps.push('q=' + enc(q));
    return path + (ps.length ? '?' + ps.join('&') : '') + hash;
  }
  /* 서버 `tracker.filter_match` 와 같은 규칙(판단 45) — 공백으로 나눈 낱말 **모두**가 글에 들거나(대소문자 무시), 번호꼴
     낱말(`12`·`#12`)은 `ids` 가운데 하나가 그 숫자로 시작해도 맞는다. 글의 공백 덩이는 한 칸으로 접는다. 빈 글은 모두 맞는다.
     `first`(행의 `data-first` — 행 이슈가 든 일의 처음 이슈 번호, 이슈 #20134 판단 46)가 번호꼴 낱말과 **같으면**(앞자리 아님) 그 일의 행도 맞는다 */
  function match(q, ids, text, first){
    var t = String(text == null ? '' : text).replace(/\s+/g, ' ').toLowerCase(), ws = String(q == null ? '' : q).split(/\s+/);
    ids = ids || [];
    for (var i = 0; i < ws.length; i++) {
      var w = ws[i], m = /^#?(\d+)$/.exec(w), ok = !w;
      for (var j = 0; m && !ok && j < ids.length; j++) ok = ids[j] != null && String(ids[j]).indexOf(m[1]) === 0;
      if (m && !ok && first != null && String(first) === m[1]) ok = true;
      if (!ok && t.indexOf(w.toLowerCase()) < 0) return false;
    }
    return true;
  }
  /* 칠할 낱말 — 작은 글자로, 번호꼴 낱말은 앞 `#` 를 뗀다(번호 자리에 맞은 숫자를 칠한다) */
  function words(q){
    return String(q == null ? '' : q).trim().split(/\s+/).filter(Boolean).map(function(w){
      return (/^#\d+$/.test(w) ? w.slice(1) : w).toLowerCase();
    });
  }
  /* 칸 글이 번호 하나(앞 `#` 있어도, 앞 0 없이)면 그 번호 글자, 아니면 '' — 서버 `workspan.lone_number` 와 같다 */
  function lone(q){
    var m = /^#?(\d+)$/.exec(String(q == null ? '' : q).trim());
    return m && String(parseInt(m[1], 10)) === m[1] ? m[1] : '';
  }
  /* 칸 아래 일 상태 한 줄(판단 46·56) — 목록 뿌리의 `[data-wline]` 자리를 채운다. 글은 서버 `workspan.filter_line` 과 같다:
     뿌리 `data-works`(JSON `{처음 이슈 번호: [앞부분, 일 크기]}`)의 앞부분 + 「 · 이 일 S건 가운데 목록에 k건」, k 는 `rows`(지금 보이는
     행)에서 `data-first` 가 그 번호인 수. 그 일이 `data-works` 에 없으면(목록에 행이 없다) 서버가 지은 줄(`data-wq` 가 지금 글)만 둔다 */
  function workLine(root, q, rows){
    var el = root && root.querySelector ? root.querySelector('[data-wline]') : null;
    if (!el) return;
    var n = lone(q), works = null, w = null;
    try { works = JSON.parse(root.getAttribute('data-works') || 'null'); } catch (_) { works = null; }
    w = n && works && Object.prototype.hasOwnProperty.call(works, n) ? works[n] : null;
    if (w) {
      var k = 0;
      each(rows, function(x){ if (x.getAttribute('data-first') === n) k++; });
      el.textContent = w[0] + ' · 이 일 ' + w[1] + '건 가운데 목록에 ' + k + '건';
      el.setAttribute('data-wq', n);
      el.hidden = false;
    } else if (!n || el.getAttribute('data-wq') !== n || !el.textContent) {
      el.textContent = '';
      el.hidden = true;
    }
  }
  /* 천 단위 쉼표 — 목록 머리 줄(「1,094건 · …」)과 같은 꼴 */
  function comma(n){ return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ','); }
  function list(v, q){ v = typeof v === 'function' ? v(q) : v; return v ? (v.length === undefined ? [v] : v) : []; }

  /* 칠하기 — 칸이 여럿이어도 강조 이름은 하나라 칸마다 낱말·원소를 두고 모두 모아 한 벌을 다시 단다 */
  function repaint(){
    var C = window.CSS, H = window.Highlight, R = window.Range, doc = window.document;
    if (!C || !C.highlights || !H || !R || !doc || !doc.createTreeWalker) return;
    var hl = new H();
    paints.forEach(function(p){
      if (!p.words.length) return;
      p.els.forEach(function(el){
        var tw = doc.createTreeWalker(el, 4 /* NodeFilter.SHOW_TEXT */);
        for (var n; (n = tw.nextNode());) {
          var t = n.nodeValue.toLowerCase();
          p.words.forEach(function(w){
            for (var i = t.indexOf(w); i >= 0; i = t.indexOf(w, i + w.length)) {
              var rg = new R(); rg.setStart(n, i); rg.setEnd(n, i + w.length); hl.add(rg);
            }
          });
        }
      });
    });
    C.highlights.set(HL, hl);
  }

  /* 기본 엔진 — 칸의 `data-wd-lst`(목록 뿌리 선택자) 안 `[data-title]` 행(번호는 `data-ids`)을 hidden 으로 거른다.
     이름(칠할 자리)은 행의 `[data-wd-name]`, 없으면 행 자체. Enter 는 맨 위 보이는 행의 첫 링크 */
  function basic(inp){
    var sel = inp.getAttribute('data-wd-lst');
    function rows(){ var r = sel ? document.querySelector(sel) : null; return r ? r.querySelectorAll('[data-title]') : []; }
    function shown(){ var out = []; each(rows(), function(x){ if (!x.hidden) out.push(x); }); return out; }
    return {
      apply: function(q){
        var n = 0;
        each(rows(), function(x){
          var ok = !q || match(q, (x.getAttribute('data-ids') || '').split(' ').filter(Boolean), x.getAttribute('data-title'),
                               x.getAttribute('data-first'));
          x.hidden = !ok;
          if (ok) n++;
        });
        return {n: n};
      },
      names: function(){
        var out = [];
        shown().forEach(function(x){
          var ns = x.querySelectorAll('[data-wd-name]');
          if (ns.length) each(ns, function(e){ out.push(e); }); else out.push(x);
        });
        return out;
      },
      top: function(){
        var r = shown()[0], a = !r ? null : (r.matches && r.matches('a[href]')) ? r : r.querySelector('a[href]');
        return a ? a.getAttribute('href') : null;
      }
    };
  }

  /* 나눠 싣는 목록 엔진 — 기본 엔진 위에 서버 맞춤을 얹는다. 목록 뿌리(`data-wd-lst`) 안쪽이 통째로 서버 조각이고 그 맨 앞에
     표지가 선다: `data-q` 는 서버가 거른 글, `data-wd-total` 은 그 글로 센 전체 수(안 셌거나 못 셌으면 빈 글). `load(q)` 는 뿌리
     안쪽을 그 글의 조각으로 갈고 끝나는 Promise 다 — 늦게 온 조각을 버리는 일과 실패를 알리는 일은 `load` 몫. `synced(q)` 는 지금
     목록이 그 글로 거른 조각인가다(화면 엔진이 옛 글의 「더 보기」를 숨기거나 Enter 를 미룰 때 쓴다). `b` 는 화면 행을 거르는 바탕
     엔진이다(없으면 `basic` — web/rowfind.js 가 제 것을 준다) */
  function paged(inp, load, b){
    b = b || basic(inp);
    var sel = inp.getAttribute('data-wd-lst');
    function inRoot(s){ var r = sel ? document.querySelector(sel) : null; return r ? r.querySelector(s) : null; }
    function mark(){ return inRoot('[data-wd-total]'); }
    function synced(q){ var m = mark(); return !!m && (m.getAttribute('data-q') || '') === q; }
    return {
      synced: synced,
      apply: function(q){
        var n = b.apply(q).n, t = synced(q) ? parseInt(mark().getAttribute('data-wd-total'), 10) : NaN;
        return isNaN(t) ? {n: n, more: true} : {n: t};
      },
      server: function(q){ return synced(q) ? null : load(q); },
      names: b.names,
      zero: function(){ return inRoot('[data-wd-fzero]'); },
      /* 안 맞은 동안은 화면 밖 행이 맨 위일 수 있다 — 쉬는 시간을 건너뛰어 받고 나서 고른다. 그 사이 글을 고쳤으면 안 연다 */
      top: function(q){
        var api = inp._wdFilter;
        if (synced(q) || !api) return b.top(q);
        return api.flush().then(function(){ return api.q() === q ? b.top(q) : false; });
      }
    };
  }

  /* 0건 줄 자리 — 칸에서 위로 올라가며 뒤 형제(또는 그 안)의 첫 `[data-wd-fzero]` */
  function zeroNear(box){
    for (var n = box; n && n !== document.body; n = n.parentElement) {
      for (var s = n.nextElementSibling; s; s = s.nextElementSibling) {
        if (s.matches && s.matches('[data-wd-fzero]')) return s;
        var z = s.querySelector ? s.querySelector('[data-wd-fzero]') : null;
        if (z) return z;
      }
    }
    return null;
  }

  function openSearch(q, a){
    if (window._sw && window._sw.open) { window._sw.open(null, {q: q}); return; }
    if (a) location.href = a.getAttribute('href');
  }

  function mount(inp, eng){
    if (!inp) return null;
    if (inp._wdFilter) return inp._wdFilter;
    eng = eng || basic(inp);
    var box = (inp.closest && inp.closest('[data-wd-fbox]')) || inp.parentElement;
    var out = box ? box.querySelector('[data-wd-fcount]') : null, clr = box ? box.querySelector('[data-wd-fclear]') : null,
        kbd = box ? box.querySelector('kbd') : null;
    var unit = inp.getAttribute('data-unit') || '', nourl = inp.hasAttribute('data-wd-nourl');
    /* 전체 수는 칸의 속성에서 그때그때 읽는다 — 화면 엔진(web/rowfind.js)이 목록 조각을 다시 받은 뒤 속성을 고친다 */
    function total(){ var n = parseInt(inp.getAttribute('data-wd-total-all') || '', 10); return isNaN(n) ? null : n; }
    var timer = null, seq = 0, paint = {inp: inp, words: [], els: []}, d = window.document;
    /* 다시 붙일 때(목록 판·시트가 칸을 새로 그린다) 문서에서 빠진 칸의 칠하기는 버린다 — 떨어진 원소를 계속 칠하지 않게 */
    if (d && d.contains) paints = paints.filter(function(p){ return d.contains(p.inp); });
    paints.push(paint);

    function val(){ return inp.value.trim(); }
    function zero(){ return eng.zero ? list(eng.zero)[0] || null : zeroNear(box); }
    /* `say` — 글 없이 칩 필터만 켠 0건의 글(화면 엔진의 `zero`, #20485 판단 15). 찾을 글이 없으니 검색 창 단추는 숨긴다 */
    function fillZero(z, q, say){
      var subj = z.getAttribute('data-subj') || '', p = z.querySelector('[data-wd-fzt]'), a = z.querySelector('a[data-sw-q]');
      if (p) p.textContent = q ? '「' + q + '」에 맞는 ' + subj + ' 없다' : say;
      if (a) a.hidden = !q;
      if (a && q) {
        var base = a.getAttribute('data-search');
        if (base === null) { base = a.getAttribute('href') || ''; a.setAttribute('data-search', base); }
        a.setAttribute('data-sw-q', q);
        a.setAttribute('href', base + enc(q));
        (a.querySelector('[data-wd-fzb]') || a).textContent = '통합 검색에서 「' + q + '」 찾기';   /* 글 자리만 — 아이콘은 남는다(1-8) */
      }
    }
    /* 화면 맞춤의 결과를 칸에 — 수·지우기·kbd·0건 줄·목록 밖 절·칠하기 */
    function show(res, q){
      res = res || {};
      var n = typeof res.n === 'number' ? res.n : null;
      var ns = n === null ? '' : comma(n), lit = !!q || res.on === true;
      /* 전체를 아는 칸(`data-wd-total-all`)은 필터가 걸린 동안(글이 있거나 칩 필터가 켜짐 — `res.on`) 「센 것 n/전체건」(#20485 판단 91) */
      if (out) out.textContent = n === null || !lit ? '' : (unit ? unit + ' ' : '') + ns
        + (total() !== null ? '/' + comma(total()) : '') + '건' + (res.more ? '+' : '');
      if (clr) clr.hidden = !inp.value;
      if (kbd) kbd.hidden = !!inp.value;
      var z = zero();
      if (z) {
        var none = (!!q || !!res.zero) && n === 0 && !res.more && !res.beside;   /* `beside` — 센 수 밖에 보이는 행(이슈 화면의 두 탭 층) */
        z.hidden = !none;
        if (none) fillZero(z, q, res.zero);
      }
      each(document.querySelectorAll('[data-wd-fhide]'), function(x){
        if (!x.hasAttribute('data-wd-fh0')) x.setAttribute('data-wd-fh0', x.hidden ? '1' : '0');
        x.hidden = q ? true : x.getAttribute('data-wd-fh0') === '1';
      });
      paint.words = q ? words(q).concat(eng.words ? eng.words(q) : []) : [];
      paint.els = q ? list(eng.names || null, q) : [];
      repaint();
    }
    function sync(q){
      var u = nourl ? false : eng.url ? eng.url(q) : null;
      if (u === false) return;
      if (typeof u !== 'string') u = withQ(location.pathname + location.search, q) + location.hash;
      try { history.replaceState(history.state, '', u); } catch (_) {}
      each(document.querySelectorAll('[data-keepq]'), function(x){
        if (x.tagName === 'A') x.setAttribute('href', withQ(x.getAttribute('href'), q));
        else if (x.tagName === 'OPTION') x.value = withQ(x.value, q);
        else if (x.tagName === 'INPUT') x.value = q;
      });
    }
    /* 150ms 쉰 뒤(또는 `flush()`) — 주소와 서버 맞춤. 서버가 끝나면 그때도 같은 글일 때만 수를 고친다 */
    function settle(){
      clearTimeout(timer);
      timer = null;
      var q = val(), n = ++seq;
      sync(q);
      var p = eng.server ? eng.server(q) : null;
      if (!p || !p.then) return Promise.resolve();
      return p.then(function(){ if (n === seq && val() === q) show(eng.apply(q), q); }, function(){});
    }
    function run(){
      var q = val();
      show(eng.apply(q), q);
      clearTimeout(timer);
      timer = setTimeout(settle, DEBOUNCE);
    }
    function set(q){ inp.value = q == null ? '' : String(q); run(); }

    function go(h, q){
      if (h === false) return;
      if (typeof h === 'string' && h) { location.href = h; return; }
      var z = zero();
      openSearch(q, z ? z.querySelector('a[data-sw-q]') : null);
    }
    inp.addEventListener('input', run);
    inp.addEventListener('keydown', function(e){
      if (e.isComposing || e.keyCode === 229 || e.ctrlKey || e.metaKey || e.altKey) return;
      if (e.key === 'Enter' && e.shiftKey) return;        /* Shift+Enter 는 칸 몫이 아니다(Esc 는 Shift 와 상관없이 칸 몫) */
      if (e.key === 'Escape') {
        e.preventDefault();
        if (inp.value) set(''); else inp.blur();
      } else if (e.key === 'Enter') {
        e.preventDefault();
        var q = val();
        if (!q) return;
        var h = eng.top ? eng.top(q) : null;
        if (h && typeof h.then === 'function') h.then(function(v){ go(v, q); }); else go(h, q);
      }
    });
    if (clr) clr.addEventListener('click', function(){ set(''); inp.focus(); });

    /* redraw — 지금 글로 화면 맞춤만 다시(주소도 서버도 안 건드린다). 화면이 글 밖의 필터를 바꿨을 때(이슈 #20525 판 2) */
    var api = {run: run, q: val, set: set, flush: settle, redraw: function(){ show(eng.apply(val()), val()); }};
    inp._wdFilter = api;
    /* 주소 q 로 그린 칸 — 수·0건 줄·칠하기만(주소는 이미 그 글이다). 전체를 아는 칸은 글이 없어도 — 칩 필터가 켜진 채 그렸을 수 있다 */
    if (val() || total() !== null) show(eng.apply(val()), val());
    return api;
  }

  /* 0건 줄의 검색 창 단추 — 그 자리에서 창을 연다(새 탭·가운데 단추는 링크대로) */
  document.addEventListener('click', function(e){
    var a = e.target && e.target.closest ? e.target.closest('[data-wd-fzero] a[data-sw-q]') : null;
    if (!a || e.defaultPrevented || !window._sw || e.button || e.ctrlKey || e.metaKey || e.shiftKey) return;
    e.preventDefault();
    window._sw.open(null, {q: a.getAttribute('data-sw-q')});
  });

  /* withQ·enc 는 화면 엔진이 서버 조각 주소를 만들 때 쓴다(같은 q 규칙) */
  window.wdFilter = {match: match, words: words, mount: mount, basic: basic, paged: paged, withQ: withQ, enc: enc,
                     lone: lone, workLine: workLine};
})();
