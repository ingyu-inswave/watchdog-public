/* 만든 순의 가벼운 판(이슈 #2344 판 2, 판단 18·20·21·36·42, r1 점검 문항 6·8·14·28·29) — `made_view.render_page` 끝 인라인,
   `madelist.js`·`issuefind.js` 뒤. 주소 접두는 `window.WD_BASE`. 판 내용은 서버 조각 `GET /issues/<번호>/peek`(`made_view.render_peek`)이고 여기서는 싣고 넘기기만
   한다. 자리는 data 속성으로 찾는다 — 목록 뿌리 `[data-pane=made]`, 판 자리 `aside[data-mv-side]`(뿌리 밖 형제라 거르기 칸의 서버
   맞춤이 뿌리째 갈아 끼워도 남는다), 두 단 틀 `[data-mv-cols]`.
   - 행 누름·Enter(`a.mv-row` — Enter 는 링크 누름이라 같은 길이다): 1180px 이상은 오른쪽 판 400px(처음엔 판 없이 목록이 폭 전부,
     판단 36). 판 머리에 이전·다음 꺾쇠와 닫기, Esc·닫기로 접는다. 고른 번호는 주소 `sel=` 에 `replaceState` 로 둔다(뒤로 가기
     기록을 늘리지 않는다) — 그 주소로 다시 오면 판이 다시 선다. 그 아래는 포인터와 상관없이 상세 시트 58%(web/sheet.js
     `esqSheet.open` — 위로 끌면 92%, 아래로 끌면·Esc·바깥 누름이면 닫힘). 시트가 열린 것은 주소에 남기지 않는다(문항 6).
     시트는 셸 CSS 가 터치 폭에서만 그리므로 마우스 좁은 창은 `html.mv-on` 아래 같은 꼴을 web/shell.css 「만든 순」 절이 받는다(문항 28).
   - 이전·다음(판단 21) = 지금 거른 목록의 보이는 행 차례(판 1 화면 거르기 `localFilter` 가 숨긴 행은 건너뛴다). 데스크톱은 꺾쇠
     둘과 `j`/`k`·↑↓ — 판이 열린 동안 셸 단축키(web/keys.js `move`)보다 먼저 받아 같은 일(다음 행에 포커스)을 하고 판이 따라간다.
     새 글자는 없다(문항 29). 폰은 시트를 가로로 밀기(web/sheet.js `onSide` — 시트 폭 30%)와 시트 바닥 「이전 #N」·「다음 #N」.
     받은 끝을 넘으면 `window._mvMore()`(madelist.js 「다음 100건」)로 받아 이어 가고, 못 받으면 그 자리에 멈춘다 — 목록 끝에
     「못 받음」 줄, 다음 단추는 「다음 100건을 받지 못했다」(문항 14). 판이 닫혀 있어도 마지막 행에서 j·↓ 는 같은 길로 다음 100건을 받는다.
   - 판이 열린 동안 Tab 등으로 포커스가 다른 행에 가면 판이 따라간다. 목록이 갈아 끼워지면(`mv:rows`, madelist.js) 고른 행 표시를
     새 행에 다시 달고 꺾쇠 이름을 고친다.
   - Ctrl·Cmd·Shift·가운데 누름은 가로채지 않는다 — 행은 `/issues/<번호>` 링크 그대로 새 탭·창으로 열린다. */
(function(){
  if (window._mvp) return;
  window._mvp = 1;
  var WIDE = window.matchMedia('(min-width:1180px)');
  var EDIT = 'input,textarea,select,[contenteditable]';
  function root(){ return document.querySelector('[data-pane=made]'); }
  function side(){ return document.querySelector('[data-mv-side]'); }
  function cols(){ return document.querySelector('[data-mv-cols]'); }
  if (!root() || !side()) return;
  document.documentElement.classList.add('mv-on');
  function S(){ return window.esqSheet || null; }
  function ic(n){ return '<span class="msr" aria-hidden="true">' + n + '</span>'; }
  function esc(s){ return String(s).replace(/[&<>"]/g, function(c){ return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]; }); }
  function shown(el){ return !!el && el.getClientRects().length > 0; }
  /* 지금 거른 목록의 보이는 행 */
  function rows(){
    var r = root();
    return r ? Array.prototype.filter.call(r.querySelectorAll('a.mv-row[data-id]'), shown) : [];
  }
  function rowOf(id){ var r = root(); return r ? r.querySelector('a.mv-row[data-id="' + String(id).replace(/\D/g, '') + '"]') : null; }
  function hasMore(){ var r = root(); return !!(r && r.querySelector('a[data-mv-more]')); }
  var WDB = window.WD_BASE || '';                          /* 경로 접두(배포 사본, `ui.base_head`) */
  function setUrl(id){
    if (!history.replaceState || !window._mvParam) return;
    history.replaceState(history.state, '', window._mvParam(location.pathname + location.search, 'sel', id ? String(id) : '') + location.hash);
  }

  var cur = null, seq = 0, ft = null, moreFail = false;   /* cur: {id, mode: 'side'|'sheet'} — 지금 판에 선 이슈 */
  function sheetOpen(){ var s = S(); return !!(s && s.isOpen() && document.querySelector('.sheet .pk')); }
  function isOpen(){
    if (!cur) return false;
    if (cur.mode === 'side') return !side().hidden;
    if (!sheetOpen()) { cur = null; return false; }       /* 시트는 sheet.js 가 닫는다(끌기·바깥·Esc) — 닫혔으면 잊는다 */
    return true;
  }
  function setSel(id){
    var r = root();
    if (!r) return;
    Array.prototype.forEach.call(r.querySelectorAll('a.mv-row.sel'), function(x){ if (x.getAttribute('data-id') !== String(id)) { x.classList.remove('sel'); x.removeAttribute('aria-current'); } });
    var row = id ? rowOf(id) : null;
    if (row) { row.classList.add('sel'); row.setAttribute('aria-current', 'true'); }
    if (id) r.setAttribute('data-sel', String(id)); else r.setAttribute('data-sel', '');
  }
  function around(id){
    var rs = rows(), i = -1;
    for (var k = 0; k < rs.length; k++) if (rs[k].getAttribute('data-id') === String(id)) i = k;
    if (i < 0) return {prev: null, next: null, more: false};
    return {prev: rs[i - 1] || null, next: rs[i + 1] || null, more: !rs[i + 1] && hasMore()};
  }
  /* 이전·다음 단추의 이름 — 「이전 #N」, 끝이면 「… 없음」, 받은 끝인데 남은 것이 있으면 다음 100건을 받는다 */
  function navName(d, nb){
    var row = d < 0 ? nb.prev : nb.next, w = d < 0 ? '이전' : '다음';
    if (row) return {on: true, text: w + ' #' + row.getAttribute('data-id')};
    if (d > 0 && nb.more) return {on: true, text: moreFail ? '다음 100건을 받지 못했다 — 다시 받기' : '다음 — 다음 100건을 받아 잇는다', more: true};
    return {on: false, text: w + ' 없음'};
  }
  var CLOSE = '<button type="button" class="pk-ib" data-pk-close aria-label="판 닫기" title="판 닫기 (Esc)">' + ic('close') + '</button>';
  function decorate(box){
    var pk = box && box.querySelector('.pk');
    if (!pk || !cur) return;
    var nav = pk.querySelector('[data-pk-navs]'), nb = around(cur.id), p = navName(-1, nb), n = navName(1, nb);
    if (cur.mode === 'side') {
      if (nav) nav.innerHTML = [[-1, p, 'chevron_left', 'k'], [1, n, 'chevron_right', 'j']].map(function(x){
        return '<button type="button" class="pk-ib" data-pk-go="' + x[0] + '"' + (x[1].on ? '' : ' disabled')
          + ' aria-label="' + esc(x[1].text) + '" title="' + esc(x[1].text) + (x[1].on ? ' (' + x[3] + ')' : '') + '">' + ic(x[2]) + '</button>';
      }).join('') + CLOSE;
      return;
    }
    if (nav) nav.innerHTML = CLOSE;
    var foot = pk.querySelector('.pk-pnav');
    if (!foot) { foot = document.createElement('div'); foot.className = 'pk-pnav'; pk.appendChild(foot); }
    foot.innerHTML = '<button type="button" class="btn ghost pk-nb" data-pk-go="-1"' + (p.on ? '' : ' disabled') + '>' + ic('chevron_left')
      + '<span class="pk-lt">' + esc(p.text) + '</span></button>'
      + '<button type="button" class="btn ghost pk-nb" data-pk-go="1"' + (n.on ? '' : ' disabled') + '><span class="pk-lt">'
      + esc(n.more ? (moreFail ? '못 받음 — 다시 받기' : '다음 — 더 받기') : n.text) + '</span>' + ic('chevron_right') + '</button>';
  }
  function box(){ return cur && cur.mode === 'side' ? side() : document.querySelector('.sheet'); }
  function renav(){ if (isOpen()) decorate(box()); }
  function failHtml(id){
    var row = rowOf(id), t = row ? row.getAttribute('data-title') || '' : '';
    return '<div class="pk" data-pk="' + esc(id) + '" data-fail><div class="pk-h"><div class="pk-hx"><h2 class="pk-t"><span class="pk-no">#'
      + esc(id) + '</span> ' + esc(t) + '</h2><div class="pk-t2"><b class="mv-dng">' + ic('warning') + ' 판을 받지 못했다</b></div></div>'
      + '<div class="pk-navs" data-pk-navs></div></div><div class="pk-b"><a class="pk-line pk-acc" href="' + esc(WDB + '/issues/' + id) + '">'
      + ic('article') + '<span class="pk-lt">이슈 열기</span></a></div></div>';
  }
  function put(h){
    if (cur.mode === 'side') { side().innerHTML = h; side().removeAttribute('aria-busy'); decorate(side()); return; }
    var s = S();
    if (!s) return;
    if (!(sheetOpen() && s.swap(h))) s.open(h, {onSide: function(d){ step(d); }, label: '고른 이슈'});
    decorate(document.querySelector('.sheet'));
  }
  /* 판을 이슈 id 로 — 넓으면 오른쪽 판(주소 `sel`), 좁으면 상세 시트 */
  function show(id){
    id = String(id);
    var mode = WIDE.matches ? 'side' : 'sheet', n = ++seq;
    cur = {id: id, mode: mode};
    moreFail = false;
    setSel(id);
    if (mode === 'side') {
      var sd = side();
      if (sd.hidden || !sd.querySelector('.pk')) sd.innerHTML = '<div class="pk"><p class="pk-note">' + ic('hourglass_top') + ' 받는 중</p></div>';
      sd.setAttribute('aria-busy', 'true');
      sd.hidden = false;
      cols().setAttribute('data-two', '');
      setUrl(id);
    }
    return fetch(WDB + '/issues/' + encodeURIComponent(id) + '/peek', {credentials: 'same-origin'}).then(function(res){
      return res.text().then(function(t){ if (res.status >= 500) throw new Error(res.status); return t; });   /* 404 도 같은 꼴의 한 줄 */
    }).then(function(h){
      if (n === seq && cur && cur.id === id) put(h);
    }).catch(function(){
      if (n === seq && cur && cur.id === id) put(failHtml(id));
    });
  }
  function close(back){
    if (!cur) return;
    var was = cur;
    cur = null; seq++;
    if (was.mode === 'side') {
      var sd = side(), had = sd.contains(document.activeElement);
      sd.hidden = true; sd.innerHTML = '';
      cols().removeAttribute('data-two');
      setUrl('');
      var row = rowOf(was.id);
      if (row && (back || had)) row.focus({preventScroll: true});
    } else if (S()) S().close();
    setSel('');
  }
  function focusRow(row){ row.focus({preventScroll: true}); row.scrollIntoView({block: 'nearest'}); }
  /* 앞(-1)·뒤(1) 이슈로. 받은 끝이면 다음 100건을 받아 잇는다 — 못 받으면 그 자리에 멈추고 단추가 그렇게 말한다 */
  var busyMore = null;
  function step(d){
    if (!isOpen()) return;
    var nb = around(cur.id), row = d < 0 ? nb.prev : nb.next;
    if (row) { var go = row; show(go.getAttribute('data-id')); if (cur.mode === 'side') focusRow(go); else go.scrollIntoView({block: 'nearest'}); return; }
    if (d > 0 && nb.more) {
      var id = cur.id;
      busyMore = busyMore || window._mvMore();
      busyMore.then(function(ok){
        busyMore = null;
        if (!cur || cur.id !== id) return;
        moreFail = !ok;
        if (ok) step(1); else renav();
      });
    }
  }
  /* 판이 닫혀 있을 때 마지막 보이는 행의 j·↓ — 다음 100건을 받고 그 첫 행으로 */
  function moreFrom(row){
    var id = row.getAttribute('data-id');
    busyMore = busyMore || window._mvMore();
    busyMore.then(function(ok){
      busyMore = null;
      if (!ok) return;
      var nb = around(id);
      if (nb.next) focusRow(nb.next);
    });
  }

  document.addEventListener('click', function(e){
    if (e.defaultPrevented) return;
    var t = e.target && e.target.closest ? e.target : null;
    if (!t) return;
    var g = t.closest('[data-pk-go]');
    if (g && t.closest('.pk')) { e.preventDefault(); if (!g.disabled) step(parseInt(g.getAttribute('data-pk-go'), 10)); return; }
    if (t.closest('.pk [data-pk-close]') || (cur && cur.mode === 'sheet' && t.closest('.sheet [data-close]'))) { e.preventDefault(); close(true); return; }
    var row = t.closest('a.mv-row[data-id]');
    if (!row || !root().contains(row)) return;
    if (e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;   /* 새 탭·창은 링크 그대로 */
    /* 좁은 폭인데 시트가 없다(`chrome=0` 쪽은 sheet.js 를 안 싣는다, ui.page) — 막으면 아무것도 안 열린다. 링크 그대로 간다 */
    if (!WIDE.matches && !S()) return;
    e.preventDefault();
    if (WIDE.matches && cur && cur.mode === 'side' && cur.id === row.getAttribute('data-id') && !side().hidden) return;
    show(row.getAttribute('data-id'));
  });
  function letter(e){
    var k = e.key || '';
    if (k.length === 1) return k.toLowerCase();
    var code = e.code || '';
    return code.indexOf('Key') === 0 && code.length === 4 ? code.charAt(3).toLowerCase() : '';
  }
  function modal(){
    return Array.prototype.some.call(document.querySelectorAll('dialog[open],[aria-modal=true]'), shown)
      || document.documentElement.classList.contains('sw-open');
  }
  /* 판 키 — 문서 잡기 단계에서 받고 처리하면 막는다(keys.js 는 defaultPrevented 를 보고 비킨다). 포커스가 행·판 안·body 일 때만 */
  document.addEventListener('keydown', function(e){
    if (e.defaultPrevented || e.isComposing || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey) return;
    /* `g` 다음 글자는 화면 이동 몫이다(body.hk-g, 이슈 #20292 가3) — 여기서 먹으면 `g 9`·`g j` 같은 이동이 깨진다 */
    if (document.body.classList.contains('hk-g')) return;
    var t = e.target;
    if ((t && t.closest && t.closest(EDIT)) || modal()) return;
    var body = !t || t === document.body || t === document.documentElement;
    var onRow = t && t.matches && t.matches('a.mv-row[data-id]') && root().contains(t) ? t : null;
    var inSide = !!(t && t.closest && t.closest('[data-mv-side]'));
    var c = letter(e), k = e.key, down = c === 'j' || k === 'ArrowDown', up = c === 'k' || k === 'ArrowUp';
    if (cur && cur.mode === 'side' && isOpen()) {
      if (!onRow && !inSide && !body) return;
      if (k === 'Escape') { e.preventDefault(); close(true); return; }
      if ((down || up) && (onRow || body || c)) { e.preventDefault(); step(down ? 1 : -1); }
      return;
    }
    /* 판이 닫혀 있다 — 마지막 보이는 행의 j·↓ 만 받는다(나머지는 keys.js 의 행 이동 그대로) */
    if (down && onRow && hasMore()) {
      var rs = rows();
      if (rs[rs.length - 1] === onRow) { e.preventDefault(); moreFrom(onRow); }
    }
  }, true);
  /* 판이 열린 동안 Tab 등 키로 다른 행에 포커스가 가면 판이 따라간다 — 누름이 준 포커스는 아니다(Ctrl+누름은 새 탭만 연다) */
  var byKey = false;
  document.addEventListener('keydown', function(){ byKey = true; }, true);
  document.addEventListener('pointerdown', function(){ byKey = false; }, true);
  document.addEventListener('focusin', function(e){
    var t = e.target, row = t && t.matches && t.matches('a.mv-row[data-id]') ? t : null;
    if (!row || !byKey || !cur || cur.mode !== 'side' || side().hidden || row.getAttribute('data-id') === cur.id) return;
    clearTimeout(ft);
    ft = setTimeout(function(){ if (row.isConnected && document.activeElement === row && cur && cur.mode === 'side') show(row.getAttribute('data-id')); }, 80);
  });
  /* 목록이 갈아 끼워졌다(거르기 칸) — 고른 행 표시와 꺾쇠를 새 행에 맞춘다 */
  document.addEventListener('mv:rows', function(){
    if (cur) { setSel(cur.id); renav(); }
    else if (root() && !root().getAttribute('data-sel')) setSel('');      /* 되돌린 목록(이슈 #20685)에 남은 옛 표시 */
  });
  /* 화면 거르기(issuefind.js localFilter)가 행을 숨기고 보이면 꺾쇠 이름도 바뀐다 — 칸에 치는 대로 고친다 */
  document.addEventListener('input', function(e){
    if (e.target && e.target.matches && e.target.matches('[data-wd-filter]') && cur) setTimeout(renav, 0);
  });
  /* 폭이 넘나들면 판 꼴을 바꾼다 — 넓어지면 시트의 이슈를 오른쪽 판으로, 좁아지면 오른쪽 판을 접는다(시트로 옮기지 않는다) */
  WIDE.addEventListener('change', function(){
    if (!cur) return;
    var id = cur.id;
    if (WIDE.matches && cur.mode === 'sheet') { if (S()) S().close(); cur = null; show(id); }
    else if (!WIDE.matches && cur.mode === 'side') close(false);
  });
  /* 처음 — 주소의 `sel` 이 있으면 넓은 화면에서 그 판을 다시 세운다(행이 받은 100건 밖이어도 판은 선다) */
  var want = root().getAttribute('data-sel');
  if (want && WIDE.matches) {
    show(want);
    var r0 = rowOf(want);
    if (r0) { r0.focus({preventScroll: true}); r0.scrollIntoView({block: 'center'}); }
  }
})();
