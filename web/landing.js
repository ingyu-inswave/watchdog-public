/* 착지(이슈 #20485 6-1, 시안 판단 31·95 「손맛 값 표」) — `window.wdLand = {mark, scrollTo}`. 검색 창 「모두 보기」·주소 `at`·폰 ＋
   「필터 칸」처럼 화면이 한 행이나 칸으로 데려갈 때 쓰는 공용 모듈이다.
   - `mark(row, focusEl)`: 행에 `data-wd-at`(바탕 `--sel-bg`, web/shell.css)을 달고 `focusEl`(없으면 행 — `tabindex=-1` 을 단다)에
     초점을 준다. 붙은 찾기 줄(`[data-wd-fline]`·`.fbox-bar`)과 행이 한 화면에 들게 굴린다. 표시는 초점이 행 밖으로 나갈 때까지다
     (`focusout` 의 `relatedTarget` 이 행 밖) — 시간 값이 없다. 한 화면에 착지 표시는 하나다.
   - `scrollTo(y)`: `esqFeel.K.dur`(없으면 300ms) 동안 `requestAnimationFrame` 으로 굴린다. 곡선은 `t => 1 - (1 - t)^3`(M3 standard
     근사), `prefers-reduced-motion: reduce` 면 바로 간다. 사람이 휠·터치로 굴리면 멈춘다. 손맛 값은 설정이 아니라 코드 상수다(판단 95).
   - 따라가기: 표시한 뒤 10초 동안은 본문 높이가 바뀔 때마다 행이 화면 안인지 다시 보고, 밀려났으면 다시 굴린다. 늦게 온 조각(할 일의
     리포트·내 요청)이 위에서 차면 행이 화면 밖으로 밀렸다. 사람이 굴리거나 누르거나 글쇠를 치면 그 자리에서 놓는다.
   주소·콘솔 경로 글자를 들지 않는다. 두 번 실려도 한 벌이다. */
(function(){
  if (window.wdLand) return;
  var run = 0, PAD = 8;

  function reduced(){
    try { return !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches); } catch (_) { return false; }
  }
  function dur(){
    var K = window.esqFeel && window.esqFeel.K, d = K ? Number(K.dur) : NaN;
    return isNaN(d) ? 300 : d;
  }
  function sy(){ return window.scrollY || window.pageYOffset || 0; }
  function scrollTo(y){
    y = Math.max(0, Math.round(y));
    var my = ++run, y0 = sy(), d = dur(), t0 = null;
    if (reduced() || d <= 0 || !window.requestAnimationFrame || Math.abs(y - y0) < 1) { window.scrollTo(0, y); return; }
    function step(ts){
      if (my !== run) return;
      if (t0 === null) t0 = ts;
      var t = Math.min(1, (ts - t0) / d), e = 1 - Math.pow(1 - t, 3);
      window.scrollTo(0, y0 + (y - y0) * e);
      if (t < 1) window.requestAnimationFrame(step);
    }
    window.requestAnimationFrame(step);
  }
  /* 사람이 굴리면 굴리던 것을 놓는다 — 따라가기도 함께 */
  var FOLLOW = 10000, ro = null, lapse = 0;
  function leave(){ if (ro) { ro.disconnect(); ro = null; } clearTimeout(lapse); }
  function stop(){ run++; leave(); }
  window.addEventListener('wheel', stop, {passive: true});
  window.addEventListener('touchstart', stop, {passive: true});
  /* 잡기(capture)로 듣는다 — 글쇠나 누름으로 부른 착지는 이 뒤에 `mark` 가 불려 제 따라가기를 잃지 않는다 */
  window.addEventListener('pointerdown', leave, {passive: true, capture: true});
  window.addEventListener('keydown', leave, {passive: true, capture: true});
  function follow(row){
    leave();
    if (!window.ResizeObserver || !document.body) return;
    ro = new window.ResizeObserver(function(){
      if (!row.isConnected || !row.hasAttribute('data-wd-at')) { leave(); return; }
      reveal(row);
    });
    ro.observe(document.body);
    lapse = setTimeout(leave, FOLLOW);
  }

  /* 붙은 찾기 줄 — 붙박이(sticky·fixed)면 그 높이만큼 위를 비운다. 붙는 것이 칸 줄의 감싸개면(설정 화면 `[data-wd-fbar]`) 그쪽을 잰다 */
  function bar(){ return document.querySelector('[data-wd-fbar]') || document.querySelector('[data-wd-fline]') || document.querySelector('.fbox-bar'); }
  function stuck(el){
    try { var p = getComputedStyle(el).position; return p === 'sticky' || p === 'fixed'; } catch (_) { return false; }
  }
  /* 칸이 붙는 띠 안에 서는 화면(할 일의 갈래 띠)은 칸 자신이 아니라 가장 가까운 붙는 조상이 붙는다 — 그 조상을 잰다 */
  function pinned(el){
    for (var n = el; n && n !== document.body; n = n.parentElement) { if (stuck(n)) return n; }
    return null;
  }
  /* 행의 `scroll-margin-bottom` 은 바닥에 붙은 것(하단 탭·저장 줄)의 몫이다 — 그만큼 아래를 비운다 */
  function foot(row){
    try { return parseFloat(getComputedStyle(row).scrollMarginBottom) || 0; } catch (_) { return 0; }
  }
  /* 화면 아래에 떠 있는 것(폰 하단 탭·＋) — 행과 가로로 겹치면 그 위끝이 바닥이다. 바닥 몫을 안 적은 화면(단축키)에서도 안 가린다 */
  function floor(r, vh){
    var ih = window.innerHeight || 0;
    Array.prototype.forEach.call(document.querySelectorAll('label.fabmain, nav'), function(el){
      var b = el.getBoundingClientRect();
      if (b.height && b.top > ih / 2 && b.left < r.right && b.right > r.left && pinned(el)) vh = Math.min(vh, b.top);
    });
    return vh;
  }
  function reveal(row){
    var r = row.getBoundingClientRect(), vh = floor(r, (window.innerHeight || 0) - foot(row)), line = bar(), top = PAD, y = null;
    var pin = line && pinned(line);
    if (pin) top = Math.max(top, pin.getBoundingClientRect().bottom + PAD);
    if (r.top >= top && r.bottom <= vh - PAD) return;                    /* 이미 한 화면에 있다 */
    var rowTop = sy() + r.top, rowBot = sy() + r.bottom;
    if (line && !pin) {
      var lt = sy() + line.getBoundingClientRect().top;
      if (lt <= rowTop && rowBot - lt <= vh - 2 * PAD) y = lt - PAD;     /* 줄과 행이 함께 든다 — 줄을 맨 위로 */
    }
    if (y === null) y = rowTop - top;
    scrollTo(y);
  }

  function unmark(row){
    if (row._wdLandOff) row._wdLandOff();
    row.removeAttribute('data-wd-at');
  }
  function mark(row, focusEl){
    if (!row) return;
    Array.prototype.forEach.call(document.querySelectorAll('[data-wd-at]'), function(x){ if (x !== row) unmark(x); });
    if (row._wdLandOff) row._wdLandOff();
    var el = focusEl || row;
    if (!focusEl && !row.hasAttribute('tabindex')) row.setAttribute('tabindex', '-1');
    row.setAttribute('data-wd-at', '');
    /* 초점이 행 밖으로 나가면 뗀다 — 창을 떠난 것(relatedTarget 없음·문서가 초점을 잃음)은 나간 것이 아니다 */
    var hosts = el === row || row.contains(el) ? [row] : [row, el];
    function off(e){
      var to = e.relatedTarget;
      if (to ? hosts.some(function(h){ return h.contains(to); }) : !(document.hasFocus && document.hasFocus())) return;
      unmark(row);
    }
    hosts.forEach(function(h){ h.addEventListener('focusout', off); });
    row._wdLandOff = function(){
      hosts.forEach(function(h){ h.removeEventListener('focusout', off); });
      row._wdLandOff = null;
    };
    try { el.focus({preventScroll: true}); } catch (_) { el.focus(); }
    reveal(row);
    follow(row);
  }

  window.wdLand = {mark: mark, scrollTo: scrollTo};
})();
